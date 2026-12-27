package dto

type TelegramUpdate struct {
	// VerifiedUserID comes from authenticated ingress, independently of the claimed sender.
	VerifiedUserID int64
	SenderID       int64
	IsStart        bool
}
