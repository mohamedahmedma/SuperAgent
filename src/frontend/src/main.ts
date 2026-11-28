import { createApp } from 'vue';
import { createPinia } from 'pinia';
import App from './App.vue';
import { vLiquidGlass } from './utils/liquidGlass';
import '@fortawesome/fontawesome-free/css/all.min.css';
import '@fontsource-variable/readex-pro/wght.css';
import './assets/styles/tokens.css';
import './assets/styles/base.css';
import './assets/styles/shell.css';
import './assets/styles/chat.css';
import './assets/styles/knowledge.css';
import './assets/styles/auth.css';

const app = createApp(App);
const pinia = createPinia();

app.use(pinia);
app.directive('liquid-glass', vLiquidGlass);
app.mount('#app');
