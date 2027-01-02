package repository

import "github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/lessons/entity"

type reminderArgs entity.Reminder

func (reminderArgs) Kind() string { return "lesson_reminder" }
