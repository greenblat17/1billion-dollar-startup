"""Preserve original SDK inputs and the outputs of resolved commands."""

from alembic import op

revision = "0010"
down_revision = "0009_profile_retry"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE agent.text_turns
          ADD COLUMN facts_tool_name text CHECK (facts_tool_name IN ('save_goal', 'record_profile')),
          ADD COLUMN facts_output_on_confirmation text,
          ADD COLUMN trial_call_turn_id uuid UNIQUE REFERENCES agent.text_turns(id),
          ADD COLUMN trial_call_id text,
          ADD COLUMN trial_arguments text,
          ADD COLUMN trial_output text,
          ADD CHECK ((facts_tool_name IS NULL) = (facts_output_on_confirmation IS NULL)),
          ADD CHECK (facts_tool_name IS NULL OR
                     (profile_call_id IS NOT NULL AND
                      ((facts_tool_name = 'record_profile' AND goal_call_id IS NULL) OR
                       (facts_tool_name = 'save_goal' AND goal_call_id IS NOT NULL AND
                        goal_call_id = profile_call_id AND goal_outcome IS NOT NULL)))),
          ADD CHECK (num_nonnulls(trial_call_turn_id, trial_call_id, trial_arguments) IN (0,3)),
          ADD CHECK (trial_call_id IS NULL OR trial_operation_id IS NOT NULL),
          ADD CHECK (trial_output IS NULL OR
                     (trial_call_id IS NOT NULL AND trial_outcome IN ('confirmed','rejected')))
    """)


def downgrade() -> None:
    raise NotImplementedError("Removing SDK exchanges would lose conversation history")
