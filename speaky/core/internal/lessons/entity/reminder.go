package entity

import "time"

type Reminder struct {
	LessonID LessonID  `json:"lesson_id"`
	StartsAt time.Time `json:"starts_at"`
	RemindAt time.Time `json:"remind_at"`
}
