"""Main entry point — orchestrates search, extraction, and output."""
import os
import sys
from pathlib import Path

from search_chat.args import output_mode, parse_args
from search_chat.database import (
    close_db, find_indexed_session, get_missing_since, get_session_epochs,
    get_session_messages, index_session, jit_reindex, open_db, prune_missing,
)
from search_chat.engine import search
from search_chat.extractor import (
    build_extraction_lines, format_archive_footer, format_archive_header,
)
from search_chat.finder import (
    encode_project_path, find_current_session, get_project_dir,
    list_all_session_files, list_session_files, resolve_session_id,
    CLAUDE_PROJECTS_BASE,
)
from search_chat.lister import build_list_items
from search_chat.output import (
    format_extraction_json, format_search_results_json, format_search_results_text,
    format_session_list_json, format_session_list_text,
)
from search_chat.types import SessionFile


def main():
    # /summarize-chat mode classifier: stdin in, JSON out, no index access.
    if sys.argv[1:2] == ['--classify-summarize']:
        from search_chat.summarize_args import main as classify_main
        classify_main()
        return
    args = parse_args()
    project_path = args.project_path or os.getcwd()
    project_dir = get_project_dir(project_path)
    project_dir_name = encode_project_path(project_path)

    if not args.include_self and not args.exclude_session and project_dir.is_dir():
        current = find_current_session(project_dir)
        if current:
            args.exclude_session = current

    if args.read_result_session:
        _handle_read_result(args, project_dir)
        return

    if args.list_results_session:
        _handle_list_results(args, project_dir)
        return

    if args.list_mode:
        _handle_find(args, project_dir, project_dir_name)
        return

    if not args.query and not args.extract_session:
        print('Error: No search query or session ID provided', file=sys.stderr)
        print('Usage: search-chat.sh <query> [--extract ID] [--extract-matches]', file=sys.stderr)
        sys.exit(1)

    conn = open_db()
    try:
        session_files = _session_files_to_index(args, project_dir)
        all_scope = args.all_projects and not args.extract_session
        prune_missing(conn, session_files, None if all_scope else {project_dir_name})
        jit_reindex(conn, session_files)

        if args.extract_session:
            _handle_extract(args, conn, project_dir, project_dir_name)
        else:
            _handle_search(args, conn, project_dir, project_dir_name)
    finally:
        close_db(conn)


def _session_files_to_index(args, project_dir) -> list[SessionFile]:
    """Session files the JIT index must cover before this invocation runs.

    A cross-project search (--all-projects) must index every project: the
    index is only ever filled lazily, so scoping the reindex to the current
    project left any project never searched from inside invisible to
    --all-projects (measured 2026-09-12: 40 of the 200 newest sessions, in 16
    projects). Extraction stays project-scoped - it resolves and indexes the
    one requested session itself.
    """
    if args.all_projects and not args.extract_session:
        return list_all_session_files(include_agents=args.include_agents)
    return list_session_files(project_dir, include_agents=args.include_agents)


def _handle_extract(args, conn, project_dir, project_dir_name):
    if args.exclude_session and args.extract_session.startswith(args.exclude_session):
        print(f'Session {args.extract_session} is excluded (current session). '
              f'To extract the session you are running in, re-run with --include-self.')
        return

    file_path, resolved_id = resolve_session_id(args.extract_session, project_dir)
    if file_path is None:
        # Transcript gone from disk but still in the index (grace period):
        # serve it from the index rather than failing a search hit.
        indexed_id = find_indexed_session(conn, args.extract_session)
        if indexed_id is not None:
            print(f'Note: transcript for {indexed_id} is no longer on disk; '
                  f'serving from the search index.', file=sys.stderr)
            resolved_id = indexed_id
        elif args.auto_detected_uuid:
            print(f"Note: '{args.extract_session}' did not match any session. Searching as text.", file=sys.stderr)
            args.query = args.original_query
            args.extract_session = ''
            _handle_search(args, conn, project_dir, project_dir_name)
            return
        else:
            print(resolved_id, file=sys.stderr)
            sys.exit(1)

    if resolved_id != args.extract_session:
        print(f'Resolved partial ID to: {resolved_id}', file=sys.stderr)

    if args.query:
        word_count = len(args.query.split())
        if word_count > 4:
            print(f'Instruction: {args.query}', file=sys.stderr)
            print('(full session extracted — filter skipped for LLM interpretation)', file=sys.stderr)
            args.query = ''

    messages = get_session_messages(conn, resolved_id)
    if not messages and file_path is not None:
        sf = SessionFile(
            session_id=resolved_id, file_path=file_path,
            project_dir=project_dir_name,
            mtime=Path(file_path).stat().st_mtime,
            size=Path(file_path).stat().st_size,
        )
        index_session(conn, sf)
        messages = get_session_messages(conn, resolved_id)

    msg_dicts = [dict(m) for m in messages]

    if args.json:
        epochs = get_session_epochs(conn, resolved_id)
        epoch_dicts = [dict(e) for e in epochs] if epochs else None
        print(format_extraction_json(resolved_id, msg_dicts, epoch_dicts))
    else:
        lines = build_extraction_lines(
            msg_dicts, query=args.query or None,
            context_lines=args.context_lines,
            tail_lines=args.tail_lines, max_lines=args.max_lines,
        )
        print(format_archive_header(
            resolved_id, project=project_dir_name, query=args.query,
            context_lines=args.context_lines, tail_lines=args.tail_lines,
        ))
        for line in lines:
            print(line)
        print(format_archive_footer(mode=output_mode(args), user_text=args.user_text))


def _handle_search(args, conn, project_dir, project_dir_name):
    exclude = set()
    if args.exclude_session:
        exclude.add(args.exclude_session)

    dir_filter = None if args.all_projects else project_dir_name

    results = search(conn, args.query, project_dir=dir_filter,
                     exclude_sessions=exclude, limit=args.limit)

    # Flag hits whose transcript is gone (grace period) so the output never
    # offers a `claude --resume` that cannot work.
    missing = get_missing_since(conn, [r['session_id'] for r in results])
    for r in results:
        if r['session_id'] in missing:
            r['missing_since'] = missing[r['session_id']]

    if args.json:
        print(format_search_results_json(results))
    else:
        print(f'Query: {args.query}')
        print(f'Searching in: {project_dir}')
        print()
        print(format_search_results_text(results))

    if args.extract_matches and results:
        if not args.json:
            print()
            print('=' * 40)
            print(f'EXTRACTING TOP {args.extract_limit} MATCHES')
            print('=' * 40)
            print()

        for i, r in enumerate(results[:args.extract_limit]):
            sid = r['session_id']
            messages = get_session_messages(conn, sid)
            msg_dicts = [dict(m) for m in messages]

            if args.json:
                epochs = get_session_epochs(conn, sid)
                epoch_dicts = [dict(e) for e in epochs] if epochs else None
                print(format_extraction_json(sid, msg_dicts, epoch_dicts))
            else:
                print(f'[{i + 1}/{args.extract_limit}] Extracting: {sid}')
                lines = build_extraction_lines(msg_dicts, query=args.query or None, max_lines=args.max_lines)
                print(format_archive_header(sid, project=project_dir_name, query=args.query))
                for line in lines:
                    print(line)
                print(format_archive_footer())
                print()


def _handle_find(args, project_dir, project_dir_name):
    if args.all_projects:
        session_files = list_all_session_files(include_agents=args.include_agents)
    else:
        session_files = list_session_files(project_dir, include_agents=args.include_agents)

    if args.exclude_session:
        session_files = [
            s for s in session_files
            if not s.session_id.startswith(args.exclude_session)
        ]

    items = build_list_items(session_files, topic=args.query, limit=args.limit)

    scope_label = 'all projects' if args.all_projects else project_dir_name
    if args.json:
        print(format_session_list_json(items))
    else:
        print(format_session_list_text(items, scope_label))


def _handle_read_result(args, project_dir):
    session_dir = _find_session_dir(args.read_result_session, project_dir)
    if not session_dir:
        print(f'ERROR: Session {args.read_result_session} not found', file=sys.stderr)
        sys.exit(1)
    path = session_dir / 'tool-results' / args.read_result_file
    if path.is_file():
        print(path.read_text(encoding='utf-8', errors='replace'))
    else:
        print(f'ERROR: Tool result file not found: {args.read_result_file}', file=sys.stderr)
        sys.exit(1)


def _handle_list_results(args, project_dir):
    session_dir = _find_session_dir(args.list_results_session, project_dir)
    if not session_dir:
        print(f'ERROR: Session {args.list_results_session} not found', file=sys.stderr)
        sys.exit(1)
    print(f'=== Session: {session_dir.name} ===')
    print()
    print('--- Tool Results ---')
    tr = session_dir / 'tool-results'
    if tr.is_dir():
        for f in sorted(tr.iterdir()):
            print(f'  {f.name}  ({f.stat().st_size} bytes)')
    else:
        print('(no tool-results directory)')
    print()
    print('--- Subagents ---')
    sa = session_dir / 'subagents'
    if sa.is_dir():
        for f in sorted(sa.iterdir()):
            print(f'  {f.name}')
    else:
        print('(no subagents directory)')


def _find_session_dir(session_id: str, project_dir: Path) -> Path | None:
    candidate = project_dir / session_id
    if candidate.is_dir():
        return candidate
    if project_dir.is_dir():
        for d in project_dir.iterdir():
            if d.is_dir() and d.name.startswith(session_id):
                return d
    if CLAUDE_PROJECTS_BASE.is_dir():
        for proj in CLAUDE_PROJECTS_BASE.iterdir():
            if not proj.is_dir():
                continue
            for d in proj.iterdir():
                if d.is_dir() and d.name.startswith(session_id):
                    return d
    return None


if __name__ == '__main__':
    main()
