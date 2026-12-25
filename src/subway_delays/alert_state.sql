-- What does an alert say? The history and the live service use these functions, so both use the same rules.

-- Is the problem active or fixed? The answer is active, fixed, mixed or none.
CREATE OR REPLACE FUNCTION alert_state(header text, description text) RETURNS text
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    WITH patterns AS (
        -- ~* is a text search that ignores capital letters. \y is the edge of a word.
        -- (?!...) means "not followed by".
        SELECT
            '\ywhile (?!they|rerouted|trains? share|sharing|the trains)'
            '|\ydue to\y|because of|because\y'
            '|\yas (?:we|nypd|ems|fdny|crews|our)\y'
            '|(?:we''re|we are|crews are|are) (?:\w+ )?(?:address|investigat|request|remov|mov|respond'
            '|repair|work|perform|clean|conduct|fix|inspect|replac|get|tr|assist|mak|clear)\w*'
            '|is responding|are responding|is investigating|is conducting' AS active,
            '\yafter\y(?! \d)(?! (?:midnight|the last))|\yearlier\y'
            '|have resumed|has resumed|resumed (?:regular|normal|scheduled|making)'
            '|(?:regular|normal|scheduled) service has' AS fixed,
            -- Remove the planned work reminder. It is not about the current problem.
            -- Then change line breaks and double spaces to one space.
            regexp_replace(
                header || ' ' || regexp_replace(description, 'Planned Work Reminder.*', ''),
                '\s+', ' ', 'g'
            ) AS full_text
    ),
    matches AS (
        SELECT
            header ~* active AS header_active,
            header ~* fixed AS header_fixed,
            full_text ~* active AS text_active,
            full_text ~* fixed AS text_fixed
        FROM patterns
    )
    -- The header decides. If the header is not clear, the full text decides.
    SELECT CASE
        WHEN header_fixed AND NOT header_active THEN 'fixed'
        WHEN header_active AND NOT header_fixed THEN 'active'
        WHEN text_fixed AND NOT text_active THEN 'fixed'
        WHEN text_active AND NOT text_fixed THEN 'active'
        WHEN text_active AND text_fixed THEN 'mixed'
        ELSE 'none'
    END
    FROM matches
$$;

-- Is this a sudden problem that can delay trains? Planned work is not.
CREATE OR REPLACE FUNCTION is_unplanned(statuses text[]) RETURNS boolean
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT array_to_string(statuses, '|')
            ~ 'delays|suspended|stops-skipped|express-to-local|local-to-express|reroute'
        AND array_to_string(statuses, '|')
            !~ 'planned|weekday|weekend|special-schedule|no-scheduled'
$$;
