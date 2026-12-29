# hjemmet

A web app for one household: what is for dinner this week, and what to buy for
it. In Danish, made for a phone.

- **Madplan**: a dinner for each day, picked from the recipes, suggested, or
  typed by hand. Suggestions keep to the settings (minutes on a weekday, tags,
  ingredients nobody eats), prefer favourites and skip what was just served.
  Avoided ingredients are matched by name in the recipe, so with an allergy
  someone still has to read the recipe.
- **Næste bestilling**: what the week's dinners need, with amounts added up and
  an estimated price. Items are ticked off, marked as already at home, or always
  at home. If the plan changes an amount, the mark no longer counts. It does not
  order anything.

Tapping a dinner opens the recipe in the recipe manager, when recipe-api has a link
to it, and otherwise shows it here.

Recipes, amounts and prices come from [recipe-api](../recipe-api) over MCP; this
app only stores the plan. Nothing about a household is in this repository.

## Configuration

| Variable | |
|---|---|
| `HJEMMET_URL` | Where people reach the app, e.g. `https://hjemmet.example.com` |
| `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET` | Sign-in. Redirect URI: `<HJEMMET_URL>/login/retur`. The provider decides who gets in |
| `RECIPES_URL` | recipe-api's MCP endpoint, e.g. `https://recipes.example.com/mcp` |
| `OPGAVER_URL` | Optional: a link to [opgaver](../opgaver) at the top |
| `PGHOST`, `PGUSER`, `PGPASSWORD`, `PGDATABASE`, `PGSSLMODE`, … | PostgreSQL, as libpq reads them |
| `TZ` | Default `Europe/Copenhagen` |

It listens on port 8000, with `/healthz` (the process) and `/readyz` (the
database too). The first start makes the tables.

## Tests

Against a real PostgreSQL and the real recipe-api with made-up recipes. They
empty the database that the `PG*` variables point to.

```sh
pip install -r requirements.txt -r tests/requirements.txt
PGHOST=localhost PGUSER=postgres python -m pytest
```
