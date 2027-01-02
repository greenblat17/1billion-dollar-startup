import { test, expect } from "@playwright/test";
import cases from "../../verification/voice/cases.json" with { type: "json" };
const snapshot = cases.find((c) => c.name === "snapshot")?.response;
const launch = new URLSearchParams({
  tgWebAppVersion: "8.0",
  tgWebAppPlatform: "android",
  tgWebAppThemeParams: "{}",
  tgWebAppData: "auth_date=1&hash=test%2Bfixture",
});
const url = "/?lesson_id=l1#" + launch;
test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    Object.assign(window, { TelegramWebviewProxy: { postEvent: () => {} } });
    Object.defineProperty(navigator.mediaDevices, "getUserMedia", {
      value: async () => {
        document.body.dataset.mic = "requested";
        throw new DOMException("", "NotAllowedError");
      },
    });
  });
});
test("Telegram launch reads exactly the booked lesson with raw initData and requests mic only on gesture", async ({
  page,
}, info) => {
  const requests: string[] = [];
  await page.route("**/v1/lessons/**", async (route) => {
    const req = route.request();
    requests.push(req.method() + " " + new URL(req.url()).pathname);
    expect(req.headers()["x-telegram-init-data"]).toBe(
      "auth_date=1&hash=test%2Bfixture",
    );
    await route.fulfill({ json: snapshot });
  });
  await page.goto(url);
  await expect(page.getByText("Пробный урок · 20 мин")).toBeVisible();
  const button = page.getByRole("button", { name: "Начать урок" });
  for (const [width, height] of [
    [320, 568],
    [390, 844],
    [844, 390],
  ] as const) {
    await page.setViewportSize({ width, height });
    await expect(button).toBeInViewport({ ratio: 1 });
    await page.screenshot({
      path: info.outputPath("lesson-" + width + ".png"),
    });
  }
  await expect(page.locator("body")).not.toHaveAttribute(
    "data-mic",
    "requested",
  );
  await button.click();
  await expect(page.getByRole("alert")).toBeVisible();
  await expect(page.locator("body")).toHaveAttribute("data-mic", "requested");
  expect(requests).toEqual(["GET /v1/lessons/l1"]);
});
test("unavailable lesson never offers Join, wrong lesson data is rejected", async ({
  page,
}) => {
  await page.route("**/v1/lessons/**", (route) =>
    route.fulfill({
      json: {
        ...snapshot,
        availability: {
          ...snapshot?.availability,
          can_join: false,
          reason: "JOIN_WINDOW_EXPIRED",
        },
      },
    }),
  );
  await page.goto(url);
  await expect(page.getByText("Время подключения истекло")).toBeVisible();
  await expect(page.getByText("Начать урок")).toHaveCount(0);
  await page.goto(url.replace("lesson_id=l1", "lesson_id=l2"));
  await expect(page.getByText("Не удалось загрузить урок")).toBeVisible();
  await expect(page.locator("body")).not.toHaveAttribute(
    "data-mic",
    "requested",
  );
});
test("missing launch data or an ambiguous ID cannot start a request", async ({
  page,
}) => {
  const requests: string[] = [];
  await page.route("**/v1/lessons/**", (route) => {
    requests.push(route.request().url());
    return route.abort();
  });
  await page.goto("/?lesson_id=l1&lesson_id=l2#" + launch);
  await expect(page.getByText("Не удалось открыть урок")).toBeVisible();
  await page.goto("/?lesson_id=l1");
  await expect(
    page.getByText("Откройте урок из чата с Сашей в Telegram."),
  ).toBeVisible();
  expect(requests).toEqual([]);
});
test("countdown rechecks Core before it enables Join", async ({ page }) => {
  await page.clock.install({ time: new Date("2030-01-02T09:54:50Z") });
  await page.clock.pauseAt(new Date("2030-01-02T09:54:59Z"));
  let reads = 0;
  await page.route("**/v1/lessons/**", async (route) => {
    reads++;
    const early = {
      ...snapshot,
      server_time: "2030-01-02T09:54:59Z",
      availability: {
        ...snapshot?.availability,
        can_join: false,
        reason: "JOIN_TOO_EARLY",
      },
    };
    await route.fulfill({ json: reads === 1 ? early : snapshot });
  });
  await page.goto(url);
  const start = page.getByRole("button", { name: "Начать урок" });
  await expect(start).toBeDisabled();
  await page.clock.fastForward(1100);
  await expect(start).toBeEnabled();
  expect(reads).toBe(2);
  await expect(page.locator("body")).not.toHaveAttribute(
    "data-mic",
    "requested",
  );
});
