# Status: done

- Tests, from a clean copy: `55 passed in 12.74s` (`uv run pytest -q`)
- Demo: `uv run breakwho demo`, offline, 12 seconds, writes `demo/index.html`

| Criterion | Evidence |
|---|---|
| 1. Lists what clients could lose | `test_each_kind_of_change_is_listed`, `test_additions_are_not_changes`. All 23 data entries in GitHub's changelog found (`bench/results/changelog.json`) |
| 2. Exact line, through variables, helpers and files | `test_reads_are_followed`, `test_following_a_reply_across_files`, `test_two_callers_of_a_helper_are_kept_apart` |
| 3. Look-alikes stay quiet | `test_look_alikes_are_not_reported` |
| 4. Says what happens | `test_crash_or_quiet`, `test_status_and_value_checks`, `test_what_is_sent_counts_too` |
| 5. "Check by hand" when the reply is lost | `test_verdicts`, `test_code_that_already_picks_by_version_is_only_a_maybe` |
| 6. Client code is never run, odd code is survived | `test_broken_or_odd_code_does_not_crash`, `test_schemas_that_contain_themselves_do_not_hang`, `test_page_cannot_be_broken_by_client_code` |
| 7. Offline demo page | `test_demo_is_offline_and_self_contained`, viewed at 1280 and 375 pixels wide |

## Known gaps

- Misses 30% of the compiler's lines in the held-out what-if test. Word search misses 7%, with a list 12 times longer.
- The real API change breaks only one held-out project, so the larger test uses a made-up change on real code.
- The check of 50 extra lines was done by an AI agent, not a person.
- The scanner was changed once after the held-out test. The README shows the result from before that change.
- JavaScript and TypeScript only.
