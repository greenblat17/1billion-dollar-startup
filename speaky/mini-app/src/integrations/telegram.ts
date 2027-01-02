import {
  createPostEvent,
  init,
  onEvent,
  parseLaunchParams,
  supports,
} from "@tma.js/sdk-react";
import { z } from "zod";

export function telegram() {
  const params = parseLaunchParams(window.location.hash.slice(1));
  const version = params.tgWebAppVersion;
  const post = createPostEvent(version, { onUnsupported: () => {} });
  init({ launchParams: params, postEvent: post, acceptCustomStyles: false });
  post("web_app_ready");
  post("web_app_expand");
  post("web_app_set_background_color", { color: "#111111" });
  if (supports("web_app_set_header_color", "color", version))
    post("web_app_set_header_color", { color: "#111111" });
  for (const event of [
    "safe_area_changed",
    "content_safe_area_changed",
  ] as const) {
    onEvent(event, (insets) => {
      for (const [edge, value] of Object.entries(insets))
        document.documentElement.style.setProperty(
          "--" + event + "-" + edge,
          value + "px",
        );
    });
  }
  post("web_app_request_safe_area");
  post("web_app_request_content_safe_area");
  onEvent("fullscreen_failed", () => post("web_app_expand"));
  post("web_app_request_fullscreen");
  return {
    initData: params.tgWebAppData,
    close: () => post("web_app_close"),
    call(active: boolean) {
      post("web_app_setup_closing_behavior", { need_confirmation: active });
      post("web_app_setup_swipe_behavior", { allow_vertical_swipe: !active });
    },
    observe(update: (hidden: boolean) => void) {
      let minimized = false;
      const visibility = () => update(minimized || document.hidden);
      onEvent("visibility_changed", ({ is_visible }) => {
        minimized = !is_visible;
        visibility();
      });
      document.addEventListener("visibilitychange", visibility);
      window.addEventListener("pagehide", () => update(true));
      window.addEventListener("pageshow", visibility);
      visibility();
    },
  };
}
export function lessonId() {
  const ids = new URLSearchParams(location.search).getAll("lesson_id");
  return ids.length === 1
    ? z
        .string()
        .regex(/^[A-Za-z0-9_-]+$/)
        .safeParse(ids[0]).data
    : undefined;
}
