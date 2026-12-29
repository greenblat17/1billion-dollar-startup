package handlers

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"regexp"
	"strings"
	"time"
	_ "time/tzdata"

	lessons "github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/lessons/entity"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/studentapi"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/entity"
)

type TrialService interface {
	ScheduleTrial(context.Context, entity.StudentID, entity.OperationID, entity.Execution, lessons.Schedule) (lessons.Trial, error)
	TrialOperation(context.Context, entity.StudentID, entity.OperationID) (lessons.Trial, error)
	CurrentTrial(context.Context, entity.StudentID) (lessons.Trial, error)
}

type AgentHandler struct {
	Handler
	Trials TrialService
}

var trialTimestamp = regexp.MustCompile(`^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?(Z|[+-]([01][0-9]|2[0-3]):[0-5][0-9])$`)

func parseSchedule(input studentapi.TrialWrite) (lessons.Schedule, bool) {
	if input.DurationMinutes <= 0 || input.Timezone == "" || input.Timezone == "Local" || !trialTimestamp.MatchString(input.StartsAt) {
		return lessons.Schedule{}, false
	}
	start, err := time.Parse(time.RFC3339Nano, input.StartsAt)
	if err != nil || start.UTC().Year() > 9999 {
		return lessons.Schedule{}, false
	}
	location, err := time.LoadLocation(input.Timezone)
	if err != nil {
		return lessons.Schedule{}, false
	}
	_, offset := start.Zone()
	_, expected := start.In(location).Zone()
	if !strings.HasSuffix(input.StartsAt, "Z") && offset != expected {
		return lessons.Schedule{}, false
	}
	return lessons.Schedule{StartsAt: start.UTC(), Timezone: input.Timezone, DurationMinutes: input.DurationMinutes}, true
}

func (h AgentHandler) ScheduleTrial(w http.ResponseWriter, r *http.Request, id studentapi.StudentPath, params studentapi.ScheduleTrialParams) {
	if !validOwner(w, r, id, params.XStudentID, params.XCorrelationID) {
		return
	}
	var input studentapi.TrialWrite
	if !decodeCommand(r, &input) || strings.TrimSpace(input.OperationId) == "" {
		InvalidRequest(w, r, nil)
		return
	}
	execution, ok := parseExecution(input.Execution)
	if !ok {
		InvalidRequest(w, r, nil)
		return
	}
	schedule, ok := parseSchedule(input)
	if !ok {
		writeContextError(w, r, http.StatusUnprocessableEntity, "VALIDATION_ERROR")
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), h.timeout)
	defer cancel()
	trial, err := h.Trials.ScheduleTrial(ctx, entity.StudentID(id), entity.OperationID(input.OperationId), execution, schedule)
	switch {
	case errors.Is(err, lessons.ErrGoalRequired):
		writeContextError(w, r, http.StatusUnprocessableEntity, "GOAL_REQUIRED")
	case errors.Is(err, lessons.ErrInvalidSchedule):
		writeContextError(w, r, http.StatusUnprocessableEntity, "VALIDATION_ERROR")
	case errors.Is(err, lessons.ErrTrialUsed):
		writeContextError(w, r, http.StatusConflict, "TRIAL_USED")
	case errors.Is(err, lessons.ErrLessonConflict):
		writeContextError(w, r, http.StatusConflict, "LESSON_CONFLICT")
	case err != nil:
		h.writeError(ctx, w, r, err)
	default:
		writeTrial(w, id, input.OperationId, trial)
	}
}

func (h AgentHandler) GetTrialOperationResult(w http.ResponseWriter, r *http.Request, op studentapi.ID, params studentapi.GetTrialOperationResultParams) {
	if params.XStudentID == "" || params.XCorrelationID == "" || op == "" {
		InvalidRequest(w, r, nil)
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), h.timeout)
	defer cancel()
	trial, err := h.Trials.TrialOperation(ctx, entity.StudentID(params.XStudentID), entity.OperationID(op))
	if err != nil {
		h.writeError(ctx, w, r, err)
		return
	}
	writeTrial(w, params.XStudentID, op, trial)
}

func (h AgentHandler) GetCurrentTrial(w http.ResponseWriter, r *http.Request, id studentapi.StudentPath, params studentapi.GetCurrentTrialParams) {
	if !validOwner(w, r, id, params.XStudentID, params.XCorrelationID) {
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), h.timeout)
	defer cancel()
	trial, err := h.Trials.CurrentTrial(ctx, entity.StudentID(id))
	if err != nil {
		h.writeError(ctx, w, r, err)
		return
	}
	_ = json.NewEncoder(w).Encode(studentapi.CurrentTrial{StudentId: id, Lesson: trialResponse(trial)})
}

func writeTrial(w http.ResponseWriter, id, op string, trial lessons.Trial) {
	_ = json.NewEncoder(w).Encode(studentapi.TrialSaved{
		StudentId: id, OperationId: op, Status: studentapi.TrialSavedStatusCompleted, Lesson: trialResponse(trial),
	})
}

func trialResponse(trial lessons.Trial) studentapi.TrialLesson {
	return studentapi.TrialLesson{
		LessonId: string(trial.ID), LessonType: studentapi.Trial, Status: studentapi.TrialLessonStatus(trial.Status),
		StartsAt: trial.StartsAt, Timezone: trial.Timezone, DurationMinutes: trial.DurationMinutes,
	}
}
