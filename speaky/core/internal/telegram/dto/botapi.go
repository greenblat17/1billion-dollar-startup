package dto

import "github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/entity"

type GetUpdatesResponse struct {
	OK     bool     `json:"ok"`
	Result []update `json:"result"`
}

type update struct {
	ID      int64 `json:"update_id"`
	Message struct {
		ID   int64 `json:"message_id"`
		Chat struct {
			ID   int64  `json:"id"`
			Type string `json:"type"`
		} `json:"chat"`
		From struct {
			ID  int64 `json:"id"`
			Bot bool  `json:"is_bot"`
		} `json:"from"`
		Text string `json:"text"`
	} `json:"message"`
}

func (u update) ForBot(botID entity.BotID) entity.Update {
	result := entity.Update{BotID: botID, UpdateID: entity.UpdateID(u.ID)}
	m := u.Message
	if m.Chat.Type == "private" && m.Chat.ID > 0 && m.From.ID == m.Chat.ID && !m.From.Bot && m.ID > 0 {
		result.ChatID = entity.ChatID(m.Chat.ID)
		result.SenderID = entity.SenderID(m.From.ID)
		result.MessageID = entity.MessageID(m.ID)
		result.Text = m.Text
	}
	return result
}

type ChatAction struct {
	Chat   entity.ChatID `json:"chat_id"`
	Action string        `json:"action"`
}

type WebApp struct {
	URL string `json:"url"`
}
type Button struct {
	Text   string `json:"text"`
	WebApp WebApp `json:"web_app"`
}
type Keyboard struct {
	Rows [][]Button `json:"inline_keyboard"`
}
type SendMessage struct {
	ReplyMarkup *Keyboard     `json:"reply_markup,omitempty"`
	Chat        entity.ChatID `json:"chat_id"`
	Text        string        `json:"text"`
}

type SendMessageResponse struct {
	OK        *bool `json:"ok"`
	ErrorCode int   `json:"error_code"`
	Result    struct {
		ID   int64 `json:"message_id"`
		Chat struct {
			ID entity.ChatID `json:"id"`
		} `json:"chat"`
	} `json:"result"`
}
