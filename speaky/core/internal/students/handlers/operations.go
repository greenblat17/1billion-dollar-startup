package handlers

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"strings"
	"time"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/studentapi"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/entity"
)

func validOwner(w http.ResponseWriter, r *http.Request, id, owner, correlation string) bool {
	if owner == "" || correlation == "" {
		InvalidRequest(w, r, nil)
		return false
	}
	if owner != id {
		writeContextError(w, r, http.StatusForbidden, "FORBIDDEN")
		return false
	}
	return true
}

func decodeCommand(r *http.Request, target any) bool {
	decoder := json.NewDecoder(r.Body)
	decoder.DisallowUnknownFields()
	return decoder.Decode(target) == nil && decoder.Decode(new(any)) == io.EOF
}

func parseExecution(input studentapi.Execution) (entity.Execution, bool) {
	deadline, err := time.Parse(time.RFC3339Nano, input.LeaseExpiresAt)
	if err != nil || !strings.HasSuffix(input.LeaseExpiresAt, "Z") || input.ExecutionId == "" || input.ExecutionEpoch < 1 {
		return entity.Execution{}, false
	}
	return entity.Execution{ID: entity.ExecutionID(input.ExecutionId), Epoch: input.ExecutionEpoch, Deadline: deadline}, true
}

func (h Handler) UpdateExecution(w http.ResponseWriter, r *http.Request, id studentapi.StudentPath, params studentapi.UpdateExecutionParams) {
	if !validOwner(w, r, id, params.XStudentID, params.XCorrelationID) {
		return
	}
	var input studentapi.ExecutionWrite
	if !decodeCommand(r, &input) || input.OperationId == "" || !input.Action.Valid() {
		InvalidRequest(w, r, nil)
		return
	}
	execution, ok := parseExecution(input.Execution)
	if !ok || execution.Deadline != execution.Deadline.Truncate(time.Microsecond) {
		InvalidRequest(w, r, nil)
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), h.timeout)
	defer cancel()
	err := h.service.UpdateExecution(ctx, entity.ExecutionCommand{
		StudentID: entity.StudentID(id), OperationID: entity.OperationID(input.OperationId),
		Action: entity.Action(input.Action), Execution: execution,
	})
	if err != nil {
		h.writeError(ctx, w, r, err)
		return
	}
	_ = json.NewEncoder(w).Encode(studentapi.ExecutionAck{
		OperationId: input.OperationId, StudentId: id, Status: studentapi.ExecutionAckStatusCompleted,
	})
}

func (h Handler) UpdateGoal(w http.ResponseWriter, r *http.Request, id studentapi.StudentPath, params studentapi.UpdateGoalParams) {
	if !validOwner(w, r, id, params.XStudentID, params.XCorrelationID) {
		return
	}
	var input studentapi.GoalWrite
	if !decodeCommand(r, &input) || input.OperationId == "" || input.CategoryId == "" || input.OriginalText == "" {
		InvalidRequest(w, r, nil)
		return
	}
	execution, ok := parseExecution(input.Execution)
	if !ok {
		InvalidRequest(w, r, nil)
		return
	}
	if !input.CategoryId.Valid() || strings.TrimSpace(input.OriginalText) == "" {
		writeContextError(w, r, http.StatusUnprocessableEntity, "VALIDATION_ERROR")
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), h.timeout)
	defer cancel()
	goal, err := h.service.UpdateGoal(ctx, entity.GoalWrite{
		StudentID: entity.StudentID(id), OperationID: entity.OperationID(input.OperationId),
		CategoryID: string(input.CategoryId), OriginalText: input.OriginalText, Execution: execution,
	})
	if err != nil {
		h.writeError(ctx, w, r, err)
		return
	}
	writeGoal(w, id, input.OperationId, goal)
}

func (h Handler) GetOperationResult(w http.ResponseWriter, r *http.Request, operation studentapi.ID, params studentapi.GetOperationResultParams) {
	if params.XStudentID == "" || params.XCorrelationID == "" || operation == "" {
		InvalidRequest(w, r, nil)
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), h.timeout)
	defer cancel()
	goal, err := h.service.GetOperationResult(ctx, entity.StudentID(params.XStudentID), entity.OperationID(operation))
	if err != nil {
		h.writeError(ctx, w, r, err)
		return
	}
	writeGoal(w, params.XStudentID, operation, goal)
}

func writeGoal(w http.ResponseWriter, id, operation string, goal entity.Goal) {
	_ = json.NewEncoder(w).Encode(studentapi.GoalSaved{
		StudentId: id, OperationId: operation, Status: studentapi.GoalSavedStatusCompleted,
		Goal: studentapi.Goal{GoalId: goal.GoalID, CategoryId: goal.CategoryID, OriginalText: goal.OriginalText},
	})
}
