// Entry point (design.md 5.24): styles, then the app.
import { createApp } from "vue";
import App from "./App.vue";
import "./styles/base.css";
import "./styles/sidebar.css";
import "./styles/chat.css";
import "./styles/composer.css";
import "./styles/helpers.css";
import "./styles/pages.css";
import "./styles/providers.css";

createApp(App).mount("#app");
