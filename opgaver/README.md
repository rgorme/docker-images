# opgaver

A web app for two people who share a house: who does what, without having to
discuss it. The interface is in Danish. Nothing about the household is in this
repository; it is imported into the database.

- **Three a day.** Each person gets at most three tasks to focus on, chosen once
  a day so they stay put. Daily routines are listed below them. The rest waits
  out of sight.
- **Effort is personal.** A task has a colour (easy, medium, hard) and minutes
  per person, and only that person can change theirs. The week's balance uses
  each person's own points.
- **Every task has an owner**, or they take turns. Nobody is handed a task
  without saying yes. Regular absences move tasks to the other automatically.
- **What is always there.** Work, or something on their mind every day, counts in
  the week's load without being a task. Each person adds their own, and chooses
  whether the other sees its name or only its points. `/mcp` leaves it out.
- **Relays.** A task can come after another, so whoever starts the laundry does
  not have to finish it.
- **No blame.** A missed routine is gone the next day. For other tasks each
  person chooses: be asked what got in the way, or have the other asked.
- **Morning medicine**: marked or not, and when. Never what or how much. Each
  person decides what the other may see. Anyone can tap a shared screen, so with
  "never" it is not on one. Rows are deleted after a week (a backup of the
  database keeps them for as long as it lasts).
- **`/skaerm`**: a shared screen, such as the one on the fridge, paired with a
  code from a phone.
- **`/mcp`**: lets the two of them ask Claude what is going on.

## Settings

PostgreSQL through libpq's variables (`PGHOST`, `PGUSER`, `PGPASSWORD`,
`PGDATABASE`, `PGSSLMODE`, `PGSSLROOTCERT`). The app makes its own tables.

| Variable | |
|---|---|
| `OPGAVER_URL` | Where people reach it. `https` turns on secure cookies |
| `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET` | Sign-in. The redirect URI is `$OPGAVER_URL/login/retur` |
| `HA_URL`, `HA_WEBHOOK_ID` | Home Assistant webhook that sends the messages to the phones. Without them there are none |
| `FRAME_ANCESTORS` | Pages that may show `/skaerm` in a frame |
| `MCP_TOKEN_<KEY>` | Lets the person with that key from the import use `/mcp`. At least 32 characters |
| `TZ` | Default `Europe/Copenhagen` |

The webhook gets `{"person", "title", "message", "tag", "url"}`, where `person`
is the key from the import. Messages leave the house on their way to the phones,
so what the app itself writes never mentions medicine, the tag included. Titles
of tasks and names of absences are sent as they were typed.

Run one replica: the messages are sent from the web process.

## Asking Claude

`/mcp` is an MCP server (streamable HTTP) with three tools, `today`, `week` and
`tasks`. A client sends `Authorization: Bearer <token>`, and the token says who
is asking.

It only reads. What it answers goes to Claude and so leaves the house, so
`opgaver/claude.py` picks each field by hand: the morning medicine is never in
it. Titles, steps and notes are passed on as they were typed. Asking does not
count as opening the app.

## Import

Once, into an empty database, from standard input:

```sh
python -m opgaver import < house.json
```

```json
{
  "people": [{"key": "a", "name": "A", "settings": {"messages": "one"}}, {"key": "b", "name": "B"}],
  "away": {"b": [{"weekday": 5, "weeks": "odd", "daypart": "formiddag", "label": "choir"}]},
  "tasks": [{
    "key": "wash", "title": "Vaske tøj", "category": "toej", "daypart": "altid",
    "rhythm": {"type": "interval", "days": 3, "start_in": 1},
    "first_step": "", "done_when": "", "steps": [], "tags": [], "deadline": false,
    "owner": "a", "decided": true, "effort": {"a": [1, 15], "b": [2, 15]}
  }]
}
```

`owner` can be `null` (they take turns). The rhythms are described in
`opgaver/plan.py`, the settings in `opgaver/house.py`.

The first time someone signs in, the app knows them by what the identity
provider calls them: the username is the person's `key`, or the full or first
name is their `name`. If that does not point to exactly one person who is still
free, they pick which of the two they are. Whoever can sign in can do that, so limit the application to the two of them in the
identity provider. If someone picked the wrong one, make that person free again
in the database: `UPDATE person SET subject = NULL WHERE key = 'a';`

## Nothing about the household in here

The repository is public. Names, tasks, habits and times belong in the import
file, which is never committed. That goes for examples, defaults and tests too:
make something up, and do not base it on the real ones.

## Tests

They need an empty PostgreSQL 17, given by the same `PG*` variables, which they
wipe:

```sh
pip install -r requirements.txt -r tests/requirements.txt
python -m pytest
```
