package dto

type TelegramUpdate struct {
	VerifiedUserID int64
	SenderID       int64
	IsStart        bool
}
