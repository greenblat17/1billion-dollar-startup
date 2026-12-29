package entity

type SelfReportedSkill struct {
	Skill       string `json:"skill"`
	Assessment  string `json:"assessment"`
	Description string `json:"description"`
}

type Profile struct {
	SelfReportedCEFR   *string             `json:"self_reported_cefr"`
	SelfReportedSkills []SelfReportedSkill `json:"self_reported_skills"`
	Experience         *string             `json:"experience,omitempty"`
	PreferredAddress   *string             `json:"preferred_address,omitempty"`
	DesiredResult      *string             `json:"desired_result,omitempty"`
	Deadline           *string             `json:"deadline,omitempty"`
	Availability       *string             `json:"availability,omitempty"`
}

type ProfileChanges struct {
	Profile
	HasCEFR bool `json:"has_cefr"`
}

type ProfileWrite struct {
	StudentID   StudentID
	OperationID OperationID
	Execution   Execution
	Changes     ProfileChanges
}

type ProfileOperation struct {
	Changes ProfileChanges
	Profile Profile
}
