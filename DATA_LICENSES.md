# Data sources and licences

All fetched on 2026-12-30.

## GitHub REST API description

- Source: https://github.com/github/rest-api-description, commit `f6e4f83cce295bae027f1e53bb6d36c97c945f5e`, versions `2022-11-28` and `2026-03-10`.
- Licence: MIT, "Copyright (c) 2020 GitHub". Read at https://github.com/github/rest-api-description/blob/main/LICENSE.md.
- How: anonymous download of the two JSON files and the changelog.
- In this repo: yes, both versions with the descriptions trimmed out, in `src/breakwho/demo_data/`. The full licence text is at the end of this page.

## Client code from npm

- Source: the public npm registry, https://registry.npmjs.org, 926 packages found by searching for GitHub client libraries.
- Terms: npm's crawler policy, https://docs.npmjs.com/policies/crawlers, says "it is acceptable within our terms of use to download copies of tarballs for inspection or experimentation". npm's open source terms say "You may replicate data from the Public Registry using the Public APIs per this Agreement".
- How: registry API only, one request a second. The npmjs.com website was not crawled. Nothing was installed or run.
- In this repo: source files of 99 packages whose archive contains an open licence text.

## Client code from GitHub

- Source: repositories linked from https://github.com/sdras/awesome-actions. The list itself is CC0 1.0 (its LICENSE file).
- How: one shallow anonymous `git clone` at a time. Nothing was run.
- In this repo: source files of 64 repositories that contain an open licence text.

Each client keeps its own licence: 133 MIT, 15 Apache 2.0, 14 ISC, 1 BSD. [THIRD_PARTY.md](THIRD_PARTY.md) lists every one with its version and link. The full licence texts sit beside the code in `src/breakwho/demo_data/clients.json.gz`. None of the 15 Apache 2.0 projects had a NOTICE file. Another 27 projects were left out because no such licence text was found. They count in the measurements, but their code is not here.

`bench/results/` holds project names, counts and nothing else from the clients.

## Tools

tree-sitter and its JavaScript and TypeScript grammars are MIT. They are installed as dependencies and not copied here.

## Licence of the GitHub API description

MIT License

Copyright (c) 2020 GitHub

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
