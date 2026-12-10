"""Tests for CLI argument parsing."""
from search_chat.args import output_mode, parse_args


class TestParseArgs:
    def test_simple_query(self):
        args = parse_args(['redis'])
        assert args.query == 'redis'
        assert args.limit == 10
        assert args.json is False

    def test_extract_flag(self):
        args = parse_args(['--extract', 'sess-123'])
        assert args.extract_session == 'sess-123'

    def test_limit_flag(self):
        args = parse_args(['redis', '--limit', '5'])
        assert args.limit == 5

    def test_json_flag(self):
        args = parse_args(['redis', '--json'])
        assert args.json is True

    def test_extract_matches(self):
        args = parse_args(['redis', '--extract-matches'])
        assert args.extract_matches is True

    def test_context_flag(self):
        args = parse_args(['redis', '--context', '3'])
        assert args.context_lines == 3

    def test_tail_flag(self):
        args = parse_args(['redis', '--tail', '50'])
        assert args.tail_lines == 50

    def test_all_projects(self):
        args = parse_args(['redis', '--all-projects'])
        assert args.all_projects is True

    def test_include_agents(self):
        args = parse_args(['redis', '--include-agents'])
        assert args.include_agents is True

    def test_include_self(self):
        args = parse_args(['redis', '--include-self'])
        assert args.include_self is True

    def test_exclude_session(self):
        args = parse_args(['redis', '--exclude-session', 'sess-999'])
        assert args.exclude_session == 'sess-999'

    def test_project_flag(self):
        args = parse_args(['redis', '--project', '/path/to/proj'])
        assert args.project_path == '/path/to/proj'

    def test_uuid_auto_detection_full(self):
        args = parse_args(['abcdef01-2345-6789-abcd-ef0123456789'])
        assert args.extract_session == 'abcdef01-2345-6789-abcd-ef0123456789'
        assert args.query == ''

    def test_uuid_with_filter_text(self):
        args = parse_args(['abcdef01-2345-6789-abcd-ef0123456789', 'redis', 'cache'])
        assert args.extract_session == 'abcdef01-2345-6789-abcd-ef0123456789'
        assert args.query == 'redis cache'

    def test_uuid_with_embedded_flags(self):
        args = parse_args(['abcdef01-2345-6789-abcd-ef0123456789', '--tail', '30'])
        assert args.extract_session == 'abcdef01-2345-6789-abcd-ef0123456789'
        assert args.tail_lines == 30

    def test_short_uuid_detection(self):
        args = parse_args(['abcdef01'])
        assert args.extract_session == 'abcdef01'

    def test_max_lines(self):
        args = parse_args(['--extract', 'sess-1', '--max-lines', '200'])
        assert args.max_lines == 200

    def test_multi_word_query(self):
        args = parse_args(['deploy', 'to', 'staging'])
        assert args.query == 'deploy to staging'

    def test_help_flag(self):
        import pytest
        with pytest.raises(SystemExit) as exc_info:
            parse_args(['--help'])
        assert exc_info.value.code == 0

    def test_embedded_full_uuid_in_status_bar_text(self):
        args = parse_args(['S: a1b2c3d4-1234-5678-abcd-ef0123456789 | C: [█░░░] 265k/1M | D5/7: On Pace'])
        assert args.extract_session == 'a1b2c3d4-1234-5678-abcd-ef0123456789'
        assert args.query == '265k/1M D5/7 On Pace'
        assert args.tail_lines == 0  # whole chat by default

    def test_embedded_full_uuid_in_messy_text(self):
        args = parse_args(['Session: a1b2c3d4-1234-5678-abcd-ef0123456789 | done'])
        assert args.extract_session == 'a1b2c3d4-1234-5678-abcd-ef0123456789'
        assert args.query == 'Session done'
        assert args.tail_lines == 0  # whole chat by default

    def test_embedded_full_uuid_with_remaining_filter_text(self):
        args = parse_args(['S: a1b2c3d4-1234-5678-abcd-ef0123456789 redis cache'])
        assert args.extract_session == 'a1b2c3d4-1234-5678-abcd-ef0123456789'
        assert args.query == 'redis cache'

    def test_no_embedded_short_uuid_scan_in_prose(self):
        # A bare 8-hex token that is NOT the first word must not be auto-detected:
        # the embedded second-chance scan only matches FULL UUIDs, never short hex.
        args = parse_args(['the deadc0de bug in module x'])
        assert args.extract_session == ''
        assert args.query == 'the deadc0de bug in module x'
        assert args.auto_detected_uuid is False

    def test_short_uuid_with_filter_text(self):
        # Documented form (README: `search-chat bbfba5e4 chrome tag`): a short ID
        # as the first token still extracts, with trailing words as the filter.
        args = parse_args(['bbfba5e4', 'chrome', 'tag'])
        assert args.extract_session == 'bbfba5e4'
        assert args.query == 'chrome tag'

    def test_embedded_uuid_does_not_override_explicit_extract(self):
        # Explicit --extract must never be overridden by auto-detection.
        args = parse_args(['--extract', 'sess-123', 'some a1b2c3d4 text'])
        assert args.extract_session == 'sess-123'
        assert args.query == 'some a1b2c3d4 text'

    def test_embedded_full_uuid_with_explicit_tail_flag(self):
        args = parse_args(['S: a1b2c3d4-1234-5678-abcd-ef0123456789 | C: [█░░░] 265k/1M | D5/7: On Pace', '--tail', '200'])
        assert args.extract_session == 'a1b2c3d4-1234-5678-abcd-ef0123456789'
        assert args.tail_lines == 200
        assert args.query == '265k/1M D5/7 On Pace'

    def test_long_follow_up_preserved_after_full_uuid(self):
        # Genuine follow-up words after a UUID must survive chrome-stripping.
        args = parse_args(['Session: a1b2c3d4-1234-5678-abcd-ef0123456789 please summarize the caching discussion we had'])
        assert args.extract_session == 'a1b2c3d4-1234-5678-abcd-ef0123456789'
        assert args.query == 'Session please summarize the caching discussion we had'

    def test_list_flag(self):
        args = parse_args(['--list'])
        assert args.list_mode is True
        assert args.query == ''

    def test_list_with_topic(self):
        args = parse_args(['--list', 'staging', 'deploy'])
        assert args.list_mode is True
        assert args.query == 'staging deploy'

    def test_list_all_projects(self):
        args = parse_args(['--list', 'redis', '--all-projects'])
        assert args.list_mode is True
        assert args.all_projects is True
        assert args.query == 'redis'

    def test_list_does_not_autodetect_uuid(self):
        args = parse_args(['--list', 'abcdef01'])
        assert args.list_mode is True
        assert args.extract_session == ''
        assert args.query == 'abcdef01'

    def test_multiline_short_uuid_with_filter(self):
        # The reported case: a slash arg arrives as one argv element with a
        # newline separating the session id from a follow-up filter phrase.
        args = parse_args(['fa920eeb\n\nit still xeems unresolved'])
        assert args.extract_session == 'fa920eeb'
        assert args.query == 'it still xeems unresolved'
        assert args.tail_lines == 0  # whole chat by default

    def test_multiline_full_uuid_with_filter(self):
        args = parse_args(['abcdef01-2345-6789-abcd-ef0123456789\nredis cache'])
        assert args.extract_session == 'abcdef01-2345-6789-abcd-ef0123456789'
        assert args.query == 'redis cache'

    def test_multiline_text_search_collapses_newline(self):
        # A pure text search spanning lines must NOT carry a literal newline into
        # the query — the newline would break FTS5 / regex matching downstream.
        args = parse_args(['some multi\nline search'])
        assert args.extract_session == ''
        assert args.query == 'some multi line search'
        assert '\n' not in args.query

    def test_multiline_text_search_collapses_tabs_and_runs(self):
        args = parse_args(['deploy\t\tto   staging\n\n'])
        assert args.query == 'deploy to staging'
        assert '\n' not in args.query
        assert '\t' not in args.query

    def test_bare_separator_discards_trailing_prose_short_uuid(self):
        # User types: `search-chat c80ee9c2 -- tail 200` — the `--` separates
        # the session ID from natural-language follow-up.  The trailing words
        # must NOT become a filter.
        args = parse_args(['c80ee9c2', '--', 'tail', '200'])
        assert args.extract_session == 'c80ee9c2'
        assert args.query == ''
        assert args.tail_lines == 0  # whole chat by default

    def test_bare_separator_discards_trailing_prose_single_string(self):
        # When $ARGUMENTS arrives as one argv element the whitespace collapse
        # produces a single string; the remaining-words loop must also drop
        # everything after `--`.
        args = parse_args(['c80ee9c2 -- tail 200'])
        assert args.extract_session == 'c80ee9c2'
        assert args.query == ''
        assert args.tail_lines == 0  # whole chat by default

    def test_bare_separator_discards_trailing_prose_full_uuid(self):
        args = parse_args(['a1b2c3d4-1234-5678-abcd-ef0123456789', '--', 'summarize'])
        assert args.extract_session == 'a1b2c3d4-1234-5678-abcd-ef0123456789'
        assert args.query == ''

    def test_bare_separator_no_id_emptys_query(self):
        # Standalone `--` with no preceding ID: breaks early, empty query.
        args = parse_args(['--', 'redis', 'cache'])
        assert args.extract_session == ''
        assert args.query == ''

    # --- Whole-chat default (no implicit tail / line cap) -------------------

    def test_bare_short_id_extracts_whole_chat(self):
        args = parse_args(['f83776d1'])
        assert args.extract_session == 'f83776d1'
        assert args.tail_lines == 0
        assert args.max_lines == 0

    def test_bare_full_uuid_extracts_whole_chat(self):
        args = parse_args(['a1b2c3d4-1234-5678-abcd-ef0123456789'])
        assert args.tail_lines == 0
        assert args.max_lines == 0

    def test_explicit_extract_extracts_whole_chat(self):
        args = parse_args(['--extract', 'f83776d1'])
        assert args.tail_lines == 0
        assert args.max_lines == 0

    def test_explicit_tail_still_wins(self):
        args = parse_args(['f83776d1 --tail 50'])
        assert args.tail_lines == 50

    def test_explicit_max_lines_still_wins(self):
        args = parse_args(['f83776d1', '--max-lines', '300'])
        assert args.max_lines == 300
        args = parse_args(['f83776d1 --max-lines 300'])
        assert args.max_lines == 300

    def test_extract_matches_keeps_per_session_cap(self):
        args = parse_args(['redis', '--extract-matches'])
        assert args.max_lines == 500

    # --- Binary output mode: bare id + flags = show, ANY text = silent -------

    def test_mode_show_for_bare_id(self):
        assert output_mode(parse_args(['f83776d1'])) == 'show'

    def test_mode_show_for_bare_id_with_flags(self):
        assert output_mode(parse_args(['f83776d1 --tail 50 --context 2'])) == 'show'
        assert output_mode(parse_args(['--extract', 'f83776d1', '--tail', '50'])) == 'show'

    def test_mode_silent_for_filter_words(self):
        assert output_mode(parse_args(['bbfba5e4', 'chrome', 'tag'])) == 'silent'

    def test_mode_silent_for_multiline_instruction(self):
        args = parse_args(['f83776d1\n\nFirst of all, make it fetch the WHOLE chat by default'])
        assert output_mode(args) == 'silent'
        assert 'WHOLE chat' in args.user_text

    def test_mode_silent_for_prose_after_separator(self):
        # `--` keeps prose out of the FILTER, but it is still user text.
        args = parse_args(['c80ee9c2 -- what did we decide?'])
        assert args.query == ''
        assert output_mode(args) == 'silent'
        args = parse_args(['c80ee9c2', '--', 'what', 'did', 'we', 'decide?'])
        assert args.query == ''
        assert output_mode(args) == 'silent'

    def test_mode_silent_for_explicit_extract_with_text(self):
        assert output_mode(parse_args(['--extract', 'f83776d1', 'why', 'did', 'push', 'fail'])) == 'silent'
