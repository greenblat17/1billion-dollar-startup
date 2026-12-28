package entity

type BotID int64
type UpdateID int64
type ChatID int64
type SenderID int64
type MessageID int64

type Update struct {
	BotID     BotID
	UpdateID  UpdateID
	ChatID    ChatID
	SenderID  SenderID
	MessageID MessageID
	Text      string
}

type Message struct {
	UpdateID  UpdateID
	MessageID MessageID
	Text      string
}
