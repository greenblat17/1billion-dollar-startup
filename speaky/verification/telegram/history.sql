BEGIN READ ONLY;
SELECT coalesce(json_agg(e ORDER BY e.update_id, e.position_index), '[]') FROM (
    SELECT u.update_id, d.position_index, o.sequence_no, o.workflow_instance_id, d.workflow_id, u.chat_id, t.student_id, t.request_id, a.id AS agent_turn_id,
           t.job_id AS freeze_job, r.job_id AS agent_job, d.job_id AS delivery_job,
           a.received_at, o.question_topic, a.asked_topics, a.trial_decision, a.trial_outcome, a.trial_lesson_id, o.workflow_completed_at,
           m.body AS student, o.body AS assistant, o.message_id, d.delivery_id,
           o.delivery_id AS agent_delivery_id, o.delivery_status AS agent_outcome,
           o.external_message_id AS agent_external_id,
           d.outcome, d.external_id, d.receipt_status, h.state AS delivery_job_state
    FROM core.telegram_updates u
    JOIN core.telegram_turns t ON t.id = u.turn_id
    JOIN core.telegram_responses r ON r.turn_id = t.id
    JOIN core.telegram_deliveries d ON d.turn_id = t.id
    JOIN agent.text_turns a ON a.id::text = r.agent_turn_id
        AND a.request_id = t.request_id AND a.student_id = t.student_id
    JOIN agent.messages m ON m.turn_id = a.id AND m.role = 'user'
        AND m.update_id = u.update_id::text AND m.message_id = u.message_id::text AND m.body = u.body
    JOIN agent.messages o ON o.turn_id = a.id AND o.role = 'assistant'
        AND o.message_id = d.message_id AND o.body = d.body AND o.sequence_no > m.sequence_no
    JOIN core.river_job f ON f.id = t.job_id AND f.queue = 'telegram' AND f.state = 'completed'
    JOIN core.river_job g ON g.id = r.job_id AND g.queue = 'telegram_agent' AND g.state = 'completed'
    JOIN core.river_job h ON h.id = d.job_id AND h.queue = 'telegram_delivery' AND h.state IN ('completed', 'discarded')
    WHERE a.status = 'completed'
) e;
COMMIT;
