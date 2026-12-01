import { BRCallerLegacyApp } from "./BRCallerLegacyApp";
import { PonteApp } from "./PonteApp";

export function App() {
  const isBRCaller =
    typeof window !== "undefined" &&
    new URLSearchParams(window.location.search).get("app") === "brcaller";

  if (isBRCaller) {
    document.documentElement.removeAttribute("data-persona");
    return <BRCallerLegacyApp />;
  }

  return <PonteApp />;
}
