# breakwho

You run an API and want to change it, but a list of breaking changes does not tell you which of your clients will break. breakwho reads the old and new API description and your clients' code, then names the projects that break, the exact line, and what happens there.

![Report for GitHub's API: 5 of 163 client projects would break](demo/screenshot.png)

The demo uses a real change: GitHub's REST API moving from version `2022-11-28` to `2026-03-10`, checked against the real code of 163 open source clients. Nothing breaks until a project moves to the new version. GitHub [says](https://docs.github.com/en/rest/about-the-rest-api/api-versions) that requests without a version header get `2022-11-28`, and lists its support as ending on March 10, 2028 (read 2026-12-30).

## Quick start

```sh
uv run breakwho demo                       # offline, writes demo/index.html
uv run breakwho check old.json new.json ../client-a ../client-b
```

`check` takes two OpenAPI files in JSON and one folder per client. Add `--html report.html` or `--json report.json` to save the result, and `--fail` to stop a build when a project breaks.

## How it works

1. **Compare the two descriptions.** List what a client could lose: endpoints, reply fields, request fields, allowed values, types, status codes, and inputs that became required.
2. **Follow each reply through the code.** The JavaScript or TypeScript is parsed, never run. breakwho finds the API calls and follows what comes back through variables, loops, helpers and other files.
3. **Join the two.** A project breaks only if it reads or sends the part that went away, on the endpoint where it went away.

Every project gets one answer: would break, check by hand, uses changed endpoints but not the changed parts, or does not call a changed endpoint. "Check by hand" means a reply went into code that breakwho could not follow, or the line already picks by API version.

There is no language model in it. It is a parser and a set of rules.

## Results

**The answer key.** The TypeScript compiler was run on each client twice, with types made from the old and the new description. A line that compiles with the old types and fails with the new ones uses something that went away. This key is independent of breakwho, but it misses lines: it only sees values whose type it can follow.

**The baseline.** Search the code for the names of the fields that changed, as you might after reading a changelog.

**The held-out clients.** npm packages were used while building. Repositories from the awesome-actions list were kept for the final test.

| Held-out repositories (67 that call the API) | Lines the compiler caught | breakwho | Word search |
|---|---|---|---|
| Real change | 1 | finds 1, lists 1 line | finds 1, lists 415 lines |
| What-if change | 196 | finds 138 (70%), lists 470 lines | finds 182 (93%), lists 5,593 lines |

The real change breaks very few clients, so it is a small test. The what-if change removes 20 common reply fields, such as `title` and `id`, picked before looking at any result. It is made up, but the client code is real.

- **Word search finds more.** breakwho misses 30% of the compiler's lines in the what-if test. What it gives you is a list about 12 times shorter.
- **Are the extra lines right?** I read a random 50 of the held-out lines that breakwho lists and the compiler does not. 49 did use the removed field. One pointed at the wrong line. An AI agent did this reading, not a person, and it saw only a few lines around each one.
- **After the test** I fixed that wrong line and taught breakwho to follow values into class constructors. It now finds 144 of 196. That number is no longer a clean held-out result, so the table shows the first run.

| npm packages used while building (101 that call the API) | Lines the compiler caught | breakwho | Word search |
|---|---|---|---|
| Real change | 4 | finds 4, lists 11 lines | finds 4, lists 1,495 lines |
| What-if change | 388 | finds 376, lists 1,255 lines | finds 386, lists 15,604 lines |

**Finding the changes.** GitHub's own changelog for this version has 23 entries about the shape of the data. breakwho finds all 23. Of the 392 entry and endpoint pairs in it, breakwho finds 375. Six of the rest name endpoints that are not in the description.

**Not a perfect split.** Before the final test I had seen the results for two held-out projects, `actions/stale` and `gr2m/twitter-together`. The scanner had been frozen by then. `actions/stale` holds the one real break in the held-out half.

## Limits

- JavaScript and TypeScript clients only.
- It can only read code you have. Private clients that you cannot see stay unknown.
- It misses values passed through code it cannot follow, such as some class methods. "Uses changed endpoints, but not the changed parts" is a good sign, not a promise.
- Large bundled files are skipped and named in the report.
- It reads what the API description says. A change in behaviour that the description leaves out is invisible.
- It recognises GitHub's client library names, `fetch` and literal routes such as `GET /repos/{owner}/{repo}`. For another API, only literal routes and paths will match.

## Run the measurements again

```sh
uv run pytest
bash bench/setup.sh                        # API descriptions and the TypeScript compiler
uv run python bench/fetch_clients.py       # slow on purpose, one request a second
uv run python bench/fetch_repos.py
uv run python bench/oracle.py repos
uv run python bench/evaluate.py repos what_if
```

Results are in `bench/results/`. The first held-out run is `repos-what-if-first-look.json`.

## Data

GitHub's API description (MIT) and client code from npm and GitHub. The demo includes only clients with an MIT, Apache 2.0, ISC or BSD licence text. See [DATA_LICENSES.md](DATA_LICENSES.md) and [THIRD_PARTY.md](THIRD_PARTY.md). The code in this repo is MIT.
