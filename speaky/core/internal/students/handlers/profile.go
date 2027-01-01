package handlers

import (
	"bytes"
	"context"
	"encoding/json"
	"net/http"
	"strings"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/studentapi"
	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/students/entity"
)

func (h Handler) GetStudentProfile(w http.ResponseWriter, r *http.Request, id studentapi.StudentPath, params studentapi.GetStudentProfileParams) {
	if !validOwner(w, r, id, params.XStudentID, params.XCorrelationID) {
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), h.timeout)
	defer cancel()
	student, err := h.service.GetContext(ctx, entity.StudentID(id))
	if err != nil {
		h.writeError(ctx, w, r, err)
		return
	}
	_ = json.NewEncoder(w).Encode(struct {
		Context studentapi.StudentContext `json:"context"`
		Profile studentapi.StudentProfile `json:"profile"`
	}{studentContextResponse(student), profileResponse(student.Profile)})
}

func (h Handler) UpdateStudentProfile(w http.ResponseWriter, r *http.Request, id studentapi.StudentPath, params studentapi.UpdateStudentProfileParams) {
	if !validOwner(w, r, id, params.XStudentID, params.XCorrelationID) {
		return
	}
	var input struct {
		OperationID string               `json:"operation_id"`
		Execution   studentapi.Execution `json:"execution"`
		Changes     json.RawMessage      `json:"changes"`
	}
	if !decodeCommand(r, &input) || input.OperationID == "" || input.Changes == nil {
		InvalidRequest(w, r, nil)
		return
	}
	execution, ok := parseExecution(input.Execution)
	if !ok {
		InvalidRequest(w, r, nil)
		return
	}
	changes, ok := parseProfileChanges(input.Changes)
	if !ok {
		writeContextError(w, r, http.StatusUnprocessableEntity, "VALIDATION_ERROR")
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), h.timeout)
	defer cancel()
	profile, err := h.service.UpdateProfile(ctx, entity.ProfileWrite{
		StudentID: entity.StudentID(id), OperationID: entity.OperationID(input.OperationID),
		Changes: changes, Execution: execution,
	})
	if err != nil {
		h.writeError(ctx, w, r, err)
		return
	}
	writeProfile(w, id, input.OperationID, profile)
}

func parseProfileChanges(raw json.RawMessage) (entity.ProfileChanges, bool) {
	var fields map[string]json.RawMessage
	if json.Unmarshal(raw, &fields) != nil || len(fields) == 0 {
		return entity.ProfileChanges{}, false
	}
	var input studentapi.ProfileChanges
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	if decoder.Decode(&input) != nil {
		return entity.ProfileChanges{}, false
	}
	_, hasCEFR := fields["self_reported_cefr"]
	cefr := input.SelfReportedCefr
	// oapi-codegen also emits a string enum member for the schema's JSON null.
	if cefr != nil && (!cefr.Valid() || *cefr == studentapi.ProfileChangesSelfReportedCefrLessThannil) {
		return entity.ProfileChanges{}, false
	}
	textFields := map[string]*string{
		"experience": input.Experience, "preferred_address": input.PreferredAddress,
		"desired_result": input.DesiredResult, "deadline": input.Deadline, "availability": input.Availability,
	}
	for name := range fields {
		if name == "self_reported_cefr" || name == "self_reported_skills" {
			continue
		}
		if value := textFields[name]; value == nil || !validProfileText(*value) {
			return entity.ProfileChanges{}, false
		}
	}
	changes := entity.ProfileChanges{HasCEFR: hasCEFR, Profile: entity.Profile{
		SelfReportedCEFR: (*string)(cefr), Experience: input.Experience, PreferredAddress: input.PreferredAddress,
		DesiredResult: input.DesiredResult, Deadline: input.Deadline, Availability: input.Availability,
	}}
	if _, present := fields["self_reported_skills"]; !present {
		return changes, true
	}
	if input.SelfReportedSkills == nil {
		return entity.ProfileChanges{}, false
	}
	skills := *input.SelfReportedSkills
	changes.SelfReportedSkills = make([]entity.SelfReportedSkill, len(skills))
	seen := make(map[entity.SelfReportedSkill]bool, len(skills))
	for i, item := range skills {
		skill := entity.SelfReportedSkill{Skill: string(item.Skill), Assessment: string(item.Assessment), Description: item.Description}
		if !item.Skill.Valid() || !item.Assessment.Valid() || !validProfileText(item.Description) || seen[skill] {
			return entity.ProfileChanges{}, false
		}
		seen[skill] = true
		changes.SelfReportedSkills[i] = skill
	}
	return changes, true
}

func validProfileText(text string) bool {
	return strings.TrimSpace(text) != "" && !strings.ContainsRune(text, '\x00')
}

func (h Handler) GetProfileOperationResult(w http.ResponseWriter, r *http.Request, operation studentapi.ID, params studentapi.GetProfileOperationResultParams) {
	if params.XStudentID == "" || params.XCorrelationID == "" || operation == "" {
		InvalidRequest(w, r, nil)
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), h.timeout)
	defer cancel()
	profile, err := h.service.GetProfileOperationResult(ctx, entity.StudentID(params.XStudentID), entity.OperationID(operation))
	if err != nil {
		h.writeError(ctx, w, r, err)
		return
	}
	writeProfile(w, params.XStudentID, operation, profile)
}

func writeProfile(w http.ResponseWriter, id, operation string, profile entity.Profile) {
	_ = json.NewEncoder(w).Encode(studentapi.ProfileSaved{
		StudentId: id, OperationId: operation, Status: studentapi.ProfileSavedStatusCompleted,
		Profile: profileResponse(profile),
	})
}

func profileResponse(profile entity.Profile) studentapi.StudentProfile {
	result := studentapi.StudentProfile{
		SelfReportedCefr: (*studentapi.StudentProfileSelfReportedCefr)(profile.SelfReportedCEFR),
		Experience:       profile.Experience, PreferredAddress: profile.PreferredAddress,
		DesiredResult: profile.DesiredResult, Deadline: profile.Deadline, Availability: profile.Availability,
	}
	result.SelfReportedSkills = make([]struct {
		Assessment  studentapi.StudentProfileSelfReportedSkillsAssessment `json:"assessment"`
		Description string                                                `json:"description"`
		Skill       studentapi.StudentProfileSelfReportedSkillsSkill      `json:"skill"`
	}, len(profile.SelfReportedSkills))
	for i, skill := range profile.SelfReportedSkills {
		result.SelfReportedSkills[i].Skill = studentapi.StudentProfileSelfReportedSkillsSkill(skill.Skill)
		result.SelfReportedSkills[i].Assessment = studentapi.StudentProfileSelfReportedSkillsAssessment(skill.Assessment)
		result.SelfReportedSkills[i].Description = skill.Description
	}
	return result
}
