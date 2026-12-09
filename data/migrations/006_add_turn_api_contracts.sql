ALTER TABLE ai.conversation_turns
    ADD COLUMN IF NOT EXISTS client_turn_id uuid,
    ADD COLUMN IF NOT EXISTS turn_state text NOT NULL DEFAULT 'completed',
    ADD COLUMN IF NOT EXISTS reasoning_steps jsonb NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS datasets jsonb NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS charts jsonb NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS updated_at timestamptz NOT NULL DEFAULT now();

DO $$
DECLARE
    con_name text;
BEGIN
    SELECT c.conname INTO con_name
    FROM pg_constraint AS c
    JOIN pg_class AS rel ON rel.oid = c.conrelid
    JOIN pg_namespace AS ns ON ns.oid = rel.relnamespace
    WHERE ns.nspname = 'ai'
      AND rel.relname = 'conversation_turns'
      AND c.contype = 'c'
      AND pg_get_constraintdef(c.oid) ILIKE '%status%'
      AND pg_get_constraintdef(c.oid) NOT ILIKE '%turn_state%';

    IF con_name IS NOT NULL THEN
        EXECUTE format('ALTER TABLE ai.conversation_turns DROP CONSTRAINT %I', con_name);
    END IF;
END $$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'conversation_turns_status_check_v2'
    ) THEN
        ALTER TABLE ai.conversation_turns
            ADD CONSTRAINT conversation_turns_status_check_v2
            CHECK (status IN ('in_flight', 'answered', 'partial', 'clarification', 'unanswerable', 'error'));
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'conversation_turns_turn_state_check'
    ) THEN
        ALTER TABLE ai.conversation_turns
            ADD CONSTRAINT conversation_turns_turn_state_check
            CHECK (turn_state IN ('in_flight', 'completed', 'error'));
    END IF;
END $$;

CREATE UNIQUE INDEX IF NOT EXISTS uq_ai_turns_client_turn_id
    ON ai.conversation_turns (conversation_id, client_turn_id)
    WHERE client_turn_id IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS uq_ai_turns_single_inflight
    ON ai.conversation_turns (conversation_id)
    WHERE turn_state = 'in_flight';
