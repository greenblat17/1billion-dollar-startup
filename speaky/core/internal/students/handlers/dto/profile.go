package dto

import (
	"encoding/json"

	"github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/studentapi"
)

type ProfileResponse struct {
	Context studentapi.StudentContext `json:"context"`
	Profile studentapi.StudentProfile `json:"profile"`
}

type ProfileUpdate struct {
	OperationID string               `json:"operation_id"`
	Execution   studentapi.Execution `json:"execution"`
	Changes     json.RawMessage      `json:"changes"`
}

type ProfileSkill = struct {
	Assessment  studentapi.StudentProfileSelfReportedSkillsAssessment `json:"assessment"`
	Description string                                                `json:"description"`
	Skill       studentapi.StudentProfileSelfReportedSkillsSkill      `json:"skill"`
}

type Goal = struct {
	CategoryId   string `json:"category_id"`
	GoalId       string `json:"goal_id"`
	OriginalText string `json:"original_text"`
}
