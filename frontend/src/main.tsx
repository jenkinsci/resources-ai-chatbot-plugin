import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { Chatbot } from "./components/Chatbot";
import "./index.css";

const chatbotRoot = document.getElementById("chatbot-root")!;
// Jenkins hides the footer on narrow screens. Keep the widget available.
if (chatbotRoot.parentElement !== document.body) {
  document.body.append(chatbotRoot);
}

createRoot(chatbotRoot).render(
  <StrictMode>
    <Chatbot />
  </StrictMode>,
);
