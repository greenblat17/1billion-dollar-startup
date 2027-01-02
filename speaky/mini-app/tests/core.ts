import cases from "../../verification/voice/cases.json";
import { vi } from "vitest";

export function mockCore(...names: string[]) {
  const requests: Request[] = [];
  vi.stubGlobal("fetch", async (request: Request) => {
    requests.push(request);
    const name = names.shift();
    if (name === "lost-response") throw new TypeError("Network error");
    const scenario = cases.find(
      (entry) =>
        entry.name === (name === "reconnected" ? "client-restored" : name),
    );
    if (
      !scenario ||
      new URL(request.url).pathname !== scenario.path ||
      request.method !== scenario.method
    )
      throw new Error("Unexpected request");
    if (name === "reconnected") {
      const session = scenario.response.voice_session;
      return Response.json({
        ...scenario.response,
        voice_session: { ...session, connection_epoch: 2 },
      });
    }
    return Response.json(scenario.response, { status: scenario.status });
  });
  return requests;
}
