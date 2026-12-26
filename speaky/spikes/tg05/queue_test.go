package tg05

import (
	"context"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/riverqueue/river"
)

const setup = `
create table students (student text primary key, counter int not null default 0);
insert into students(student) values ('A'),('B');

create table inbox (
 update_id bigint primary key,
 student text not null references students,
 position int not null check (position>0),
 unique(student,position)
);

create table effects (
 ordinal bigint generated always as identity primary key,
 update_id bigint unique not null references inbox,
 job_id bigint not null,
 attempt int not null,
 owner text not null
);

create table runs (
 job_id bigint not null,
 attempt int not null,
 owner text not null,
 update_id bigint not null references inbox,
 outcome text not null,
 primary key(job_id,attempt)
);`

type update struct {
	ID       int64 `json:"update_id"`
	Student  string
	Position int
}

var (
	a1       = update{102, "A", 1}
	a2       = update{101, "A", 2}
	b1       = update{201, "B", 1}
	conflict = errors.New("same update_id, different payload")
	stale    = errors.New("stale owner")
	gap      = errors.New("missing predecessor")
)

type args struct {
	ID int64 `json:"update_id"`
}

func (args) Kind() string { return "tg05" }

func (f fixture) enqueue(ctx context.Context, tx pgx.Tx, event update) error {
	tag, err := tx.Exec(ctx, `insert into inbox values ($1,$2,$3)
  on conflict (update_id) do nothing`, event.ID, event.Student, event.Position)
	if err != nil {
		return err
	}
	if tag.RowsAffected() == 0 {
		var same bool
		if err := tx.QueryRow(ctx, `select student=$2 and position=$3 from inbox where update_id=$1`,
			event.ID, event.Student, event.Position).Scan(&same); err != nil {
			return err
		}
		if !same {
			return conflict
		}
		return nil
	}
	_, err = f.client.InsertTx(ctx, tx, args{event.ID}, nil)
	return err
}

type claim struct {
	job   *river.Job[args]
	owner string
	lease time.Duration
}

func (c claim) apply(ctx context.Context, tx pgx.Tx) (string, error) {
	var student string
	var counter, position int
	id := c.job.Args.ID
	if err := tx.QueryRow(ctx, `
  select student,counter,position from inbox join students using(student)
  where update_id=$1 for update of students`, id).Scan(&student, &counter, &position); err != nil {
		return "", err
	}
	if _, err := tx.Exec(ctx, "select id from river_job where id=$1 for update", c.job.ID); err != nil {
		return "", err
	}
	var current, unexpired bool
	if err := tx.QueryRow(ctx, `
  select state='running' and attempt=$2 and attempted_by[cardinality(attempted_by)]=$3
      and (args->>'update_id')::bigint=$4,
   clock_timestamp() < attempted_at + $5::interval
  from river_job where id=$1`, c.job.ID, c.job.Attempt, c.owner, id, c.lease).Scan(&current, &unexpired); err != nil {
		return "", err
	}
	if !current {
		return "", stale
	}
	if !unexpired {
		return "", errors.New("lease expired")
	}
	var done bool
	if err := tx.QueryRow(ctx, "select exists(select from effects where update_id=$1)", id).Scan(&done); err != nil {
		return "", err
	}
	if done {
		return "already applied", nil
	}
	if counter+1 != position {
		return "", gap
	}
	if _, err := tx.Exec(ctx, `insert into effects(update_id,job_id,attempt,owner)
  values($1,$2,$3,$4)`, id, c.job.ID, c.job.Attempt, c.owner); err != nil {
		return "", err
	}
	_, err := tx.Exec(ctx, "update students set counter=counter+1 where student=$1", student)
	return "applied", err
}
