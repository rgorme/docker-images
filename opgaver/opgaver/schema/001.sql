-- Two people share one house. Nothing here identifies them outside it.
CREATE TABLE person (
    id        int GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    key       text NOT NULL UNIQUE CHECK (key ~ '^[a-z0-9-]+$'),
    name      text NOT NULL,
    subject   text UNIQUE,                       -- the login (OIDC sub), set at the first sign-in
    last_seen timestamptz,
    settings  jsonb NOT NULL DEFAULT '{}'
);

CREATE TABLE task (
    id         int GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    title      text NOT NULL,
    category   text NOT NULL,
    tags       text[] NOT NULL DEFAULT '{}',
    first_step text NOT NULL DEFAULT '',
    done_when  text NOT NULL DEFAULT '',
    steps      text[] NOT NULL DEFAULT '{}',
    daypart    text NOT NULL CHECK (daypart IN ('morgen', 'formiddag', 'eftermiddag', 'aften', 'altid')),
    rhythm     jsonb NOT NULL,                   -- see plan.py
    deadline   boolean NOT NULL DEFAULT false,   -- it really is too late afterwards
    owner_id   int REFERENCES person,            -- NULL: they take turns
    decided    boolean NOT NULL DEFAULT true,    -- false: the owner is still to be agreed
    active     boolean NOT NULL DEFAULT true,
    created_on date NOT NULL                     -- or since when it has this rhythm
);

-- What the task costs each of them. Only the person can change their own row.
CREATE TABLE effort (
    task_id   int NOT NULL REFERENCES task ON DELETE CASCADE,
    person_id int NOT NULL REFERENCES person ON DELETE CASCADE,
    level     smallint NOT NULL CHECK (level BETWEEN 1 AND 3),
    minutes   smallint NOT NULL CHECK (minutes BETWEEN 1 AND 600),
    PRIMARY KEY (task_id, person_id)
);

CREATE TABLE occurrence (
    id         int GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    task_id    int NOT NULL REFERENCES task ON DELETE CASCADE,
    owner_id   int NOT NULL REFERENCES person,
    cover_for  int REFERENCES person,            -- the owner is away, so the other has it today
    first_due  date NOT NULL,
    due        date NOT NULL,
    status     text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'done', 'skipped', 'expired')),
    ask        boolean NOT NULL DEFAULT false,   -- ask the owner what got in the way
    reason     text,
    steps_done int[] NOT NULL DEFAULT '{}',
    started_at timestamptz,
    closed_at  timestamptz,
    closed_by  int REFERENCES person
);
-- A task never piles up: one open occurrence at a time.
CREATE UNIQUE INDEX occurrence_one_open ON occurrence (task_id) WHERE status = 'open';
CREATE INDEX occurrence_latest ON occurrence (task_id, id);
CREATE INDEX occurrence_closed ON occurrence (closed_at) WHERE status = 'done';

-- The day's three, chosen once so they stay put all day.
CREATE TABLE pick (
    person_id     int NOT NULL REFERENCES person ON DELETE CASCADE,
    day           date NOT NULL,
    occurrence_id int NOT NULL REFERENCES occurrence ON DELETE CASCADE,
    PRIMARY KEY (person_id, day, occurrence_id)
);

CREATE TABLE person_day (
    person_id int NOT NULL REFERENCES person ON DELETE CASCADE,
    day       date NOT NULL,
    low       boolean NOT NULL DEFAULT false,    -- low energy, only ever set by the person
    picked    boolean NOT NULL DEFAULT false,
    PRIMARY KEY (person_id, day)
);

CREATE TABLE day_log (day date PRIMARY KEY);

-- "Can you take this one?" Nobody is handed a task without saying yes.
CREATE TABLE offer (
    id            int GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    task_id       int NOT NULL REFERENCES task ON DELETE CASCADE,
    occurrence_id int REFERENCES occurrence ON DELETE CASCADE,  -- NULL: for good, not just this time
    turns         boolean NOT NULL DEFAULT false,               -- for good, as taking turns
    from_id       int NOT NULL REFERENCES person,
    to_id         int NOT NULL REFERENCES person,
    made_on       date NOT NULL,
    accepted      boolean                                       -- NULL: not answered
);

CREATE TABLE thanks (
    occurrence_id int NOT NULL REFERENCES occurrence ON DELETE CASCADE,
    from_id       int NOT NULL REFERENCES person,
    created_at    timestamptz NOT NULL,
    PRIMARY KEY (occurrence_id, from_id)
);

-- Regular absences, such as an evening every other week.
CREATE TABLE away (
    id        int GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    person_id int NOT NULL REFERENCES person ON DELETE CASCADE,
    weekday   smallint NOT NULL CHECK (weekday BETWEEN 0 AND 6),
    weeks     text NOT NULL CHECK (weeks IN ('all', 'even', 'odd')),
    daypart   text NOT NULL CHECK (daypart IN ('morgen', 'formiddag', 'eftermiddag', 'aften')),
    label     text NOT NULL
);

-- Morning medicine: marked or not, and when. Never what or how much.
-- Rows are deleted after a week.
CREATE TABLE medicine (
    person_id int NOT NULL REFERENCES person ON DELETE CASCADE,
    day       date NOT NULL,
    marked_at timestamptz NOT NULL,
    PRIMARY KEY (person_id, day)
);

CREATE TABLE week_review (
    week        date PRIMARY KEY,                -- the Monday
    discussions smallint CHECK (discussions BETWEEN 0 AND 2),
    note        text NOT NULL DEFAULT ''
);

CREATE TABLE session (
    token_hash bytea PRIMARY KEY,
    subject    text NOT NULL,
    expires_at timestamptz NOT NULL
);

-- A shared screen, such as the one on the fridge. Paired with a code that a
-- signed-in person types on their phone.
CREATE TABLE screen (
    id         int GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    token_hash bytea NOT NULL UNIQUE,
    code       text UNIQUE,
    name       text NOT NULL DEFAULT '',
    created_at timestamptz NOT NULL DEFAULT now(),
    approved   boolean NOT NULL DEFAULT false,
    last_seen  timestamptz
);

-- Messages already sent, so a restart never repeats one.
CREATE TABLE notice (
    person_id int NOT NULL REFERENCES person ON DELETE CASCADE,
    day       date NOT NULL,
    kind      text NOT NULL,
    PRIMARY KEY (person_id, day, kind)
);
