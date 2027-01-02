import psycopg

from speaky_agent.domain.ids import StudentID


async def lock_student(db: psycopg.AsyncConnection, student: StudentID) -> None:
    await db.execute(
        "INSERT INTO agent.conversations(student_id) VALUES (%s) ON CONFLICT DO NOTHING",
        (student,),
    )
    await db.execute(
        "SELECT 1 FROM agent.conversations WHERE student_id=%s FOR UPDATE",
        (student,),
    )
    await db.execute(
        """UPDATE agent.voice_sessions SET status='failed', termination_reason='startup_failure'
           WHERE student_id=%s AND status='initializing' AND startup_deadline<=clock_timestamp()""",
        (student,),
    )
