package botapi

import "github.com/greenblat17/1billion-dollar-startup/speaky/core/internal/telegram/entity"

type getUpdatesResponse struct {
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

func (u update) forBot(botID entity.BotID) entity.Update {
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
