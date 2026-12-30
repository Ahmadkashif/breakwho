# breakwho: spec

**User.** Someone who runs an API and wants to change it, but does not know who depends on what.

**Job.** Given the old and new API description and the code of client projects, name the projects that would break, the line that breaks, and what happens there.

## Acceptance criteria

1. Two OpenAPI files go in, and a list of what clients could lose comes out: endpoints, reply fields, request fields, allowed values, types, status codes and newly required inputs. Additions are not listed.
2. A break is reported at the exact line that reads or sends the lost part, even when the reply passed through variables, loops, helpers or another file.
3. Look-alikes stay quiet: the same word on another object, another endpoint, a webhook payload, a comment or a GraphQL query.
4. Each break says what happens: the code crashes, quietly gets `undefined`, waits for a status that never comes, or sends something no longer accepted.
5. When a reply goes into code that cannot be followed, the project is marked "check by hand", not "safe".
6. Client code is parsed and never run. Odd or broken code does not stop the scan.
7. `breakwho demo` runs offline on real API versions and real client code, and writes one self-contained page that works at phone width.

## Out of scope

- Clients in languages other than JavaScript and TypeScript.
- Private clients. Without their code there is nothing to read.
- Changes in behaviour that the API description does not record.
