-- One household. Recipes are not here: they stay in recipe-api, and a dinner
-- keeps only what is needed to show it when recipe-api does not answer.
CREATE TABLE dinner (
    day     date PRIMARY KEY,
    recipe  text,                                -- recipe-api's id; NULL: typed by hand
    title   text NOT NULL CHECK (title <> ''),
    minutes int
);

-- What someone said about an ingredient on a week's list. It counts only while
-- the list still asks for the same amount, so a changed plan asks again.
CREATE TABLE mark (
    week   date NOT NULL,                        -- the Monday
    name   text NOT NULL,
    amount text NOT NULL,
    state  text NOT NULL CHECK (state IN ('home', 'bought')),
    PRIMARY KEY (week, name)
);

-- Typed on the list by hand. Stays until it is bought.
CREATE TABLE extra (
    id        int GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    title     text NOT NULL CHECK (title <> ''),
    bought_on date
);

CREATE TABLE household (
    one      boolean PRIMARY KEY DEFAULT true CHECK (one),
    settings jsonb NOT NULL DEFAULT '{}'
);
INSERT INTO household DEFAULT VALUES;

CREATE TABLE session (
    token_hash bytea PRIMARY KEY,
    expires_at timestamptz NOT NULL
);
