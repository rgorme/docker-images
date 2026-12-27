-- What a person always carries besides the tasks: work, or something that is on
-- their mind every day. Nothing to tick off, but it counts in the week's load.
-- Only the person can change their own, and `shared` is whether the other sees
-- the name. The points are always seen, as the week would not add up otherwise.
CREATE TABLE always (
    id        int GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    person_id int NOT NULL REFERENCES person ON DELETE CASCADE,
    label     text NOT NULL,
    level     smallint NOT NULL CHECK (level BETWEEN 1 AND 3),
    hours     numeric(4, 1) CHECK (hours > 0 AND hours <= 100),  -- a week; NULL: every day, without hours
    shared    boolean NOT NULL DEFAULT false
);
