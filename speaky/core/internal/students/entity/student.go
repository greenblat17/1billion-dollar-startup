package entity

type StudentID string

type StudentContext struct {
	StudentID   StudentID
	CurrentCEFR *string
	Goal        *Goal
}

type Goal struct {
	GoalID       string
	CategoryID   string
	OriginalText string
}

type GoalWrite struct {
	StudentID    StudentID
	OperationID  OperationID
	CategoryID   string
	OriginalText string
	Execution    Execution
}
