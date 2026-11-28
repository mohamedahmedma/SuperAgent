<template>
  <aside class="sidebar">
    <div class="sidebar-header" :title="t.toggle">
      <span class="logo-icon" aria-hidden="true"><BrandLogo size="md" on-navy /></span>
      <span class="brand-copy">
        <strong lang="en" dir="ltr">chalkmind</strong>
        <small>{{ t.tagline }}</small>
      </span>
    </div>

    <nav class="sidebar-nav" :aria-label="t.nav">
      <button
        type="button"
        :class="['nav-btn', { active: chatStore.activeNav === 'newChat' }]"
        :aria-label="t.newChat"
        :title="t.newChat"
        @click="onNewChat"
      >
        <i class="fa-regular fa-pen-to-square" aria-hidden="true"></i>
        <span>{{ t.newChat }}</span>
      </button>

      <button
        type="button"
        :class="['nav-btn', { active: chatStore.activeNav === 'history' }]"
        :aria-label="t.history"
        :title="t.history"
        @click="onHistory"
      >
        <i class="fa-solid fa-clock-rotate-left" aria-hidden="true"></i>
        <span>{{ t.history }}</span>
        <small v-if="sessionStore.sessions.length" class="nav-count">
          {{ sessionStore.sessions.length }}
        </small>
      </button>

      <button
        v-if="authStore.isAdmin"
        type="button"
        :class="['nav-btn', { active: chatStore.activeNav === 'settings' }]"
        :aria-label="t.knowledge"
        :title="t.knowledge"
        @click="onSettings"
      >
        <i class="fa-regular fa-folder-open" aria-hidden="true"></i>
        <span>{{ t.knowledge }}</span>
      </button>
    </nav>

    <section v-if="authStore.isAuthenticated" class="sidebar-recents-block" :aria-label="t.recent">
      <h2 class="sidebar-section-label">{{ t.recent }}</h2>
      <div class="sidebar-recents">
        <div
          v-for="session in recentSessions"
          :key="session.session_id"
          class="recent-session-row"
        >
          <button
            type="button"
            :class="['recent-session', { active: session.session_id === chatStore.sessionId }]"
            @click="onLoadSession(session.session_id)"
          >
            <span :class="['recent-dot', { live: session.isStreaming }]" aria-hidden="true"></span>
            <span class="recent-copy">
              <strong>{{ session.title || t.untitled }}</strong>
              <small>
                <span>{{ session.isStreaming ? t.generating : t.messages(session.message_count) }}</span>
                <span>{{ formatRelativeTime(session.updated_at) }}</span>
              </small>
            </span>
          </button>
          <button
            type="button"
            class="recent-session-delete"
            :title="t.deleteSession"
            :aria-label="t.deleteSession"
            @click.stop="onDeleteRecentSession(session.session_id)"
          >
            <i class="fa-regular fa-trash-can" aria-hidden="true"></i>
          </button>
        </div>
        <p v-if="!recentSessions.length" class="recent-empty">{{ t.empty }}</p>
      </div>
    </section>

    <div class="sidebar-bottom">
      <div v-if="authStore.isAuthenticated" class="user-panel">
        <span class="user-avatar" aria-hidden="true">{{ userInitials }}</span>
        <span class="user-copy">
          <strong :title="authStore.currentUser?.username">{{ authStore.currentUser?.username }}</strong>
          <small>{{ roleLabel }}</small>
        </span>
        <span class="user-actions">
          <button
            type="button"
            class="clear-chat-btn"
            :title="t.clearChat"
            :aria-label="t.clearChat"
            @click="chatStore.handleClearChat"
          >
            <i class="fa-regular fa-trash-can" aria-hidden="true"></i>
          </button>
          <button type="button" class="settings-trigger" :title="t.settings" :aria-label="t.settings" @click="settingsOpen = true">
            <i class="fa-solid fa-sliders" aria-hidden="true"></i>
          </button>
          <button type="button" class="logout-btn" :title="t.logout" :aria-label="t.logout" @click="onLogout">
            <i class="fa-solid fa-arrow-right-from-bracket" aria-hidden="true"></i>
          </button>
        </span>
      </div>
    </div>

    <Teleport to="body">
      <Transition name="sheet">
        <div v-if="settingsOpen" class="settings-dialog-backdrop" @click.self="settingsOpen = false" @keydown.esc="settingsOpen = false">
          <section class="settings-dialog" :dir="language === 'ar' ? 'rtl' : 'ltr'" role="dialog" aria-modal="true" :aria-label="t.settings">
            <header>
              <h2>{{ t.settings }}</h2>
              <button type="button" class="settings-close" :aria-label="t.closeSettings" @click="settingsOpen = false"><i class="fa-solid fa-xmark" aria-hidden="true"></i></button>
            </header>
            <div class="settings-dialog-row">
              <div>
                <strong>{{ t.appearance }}</strong>
                <small>{{ theme === 'light' ? t.light : t.dark }}</small>
              </div>
              <ThemeToggle :theme="theme" @toggle="$emit('toggle-theme')" />
            </div>
            <div class="settings-dialog-row">
              <div>
                <strong>{{ t.language }}</strong>
                <small>{{ t.languageHint }}</small>
              </div>
              <div class="language-control" role="group" :aria-label="t.language">
                <button type="button" :class="{ active: language === 'en' }" :aria-pressed="language === 'en'" @click="$emit('set-language', 'en')">English</button>
                <button type="button" :class="{ active: language === 'ar' }" :aria-pressed="language === 'ar'" @click="$emit('set-language', 'ar')">العربية</button>
              </div>
            </div>
            <p class="settings-signature">
              <span lang="en" dir="ltr">Powered by
                <a href="https://aurexis.cc/" target="_blank" rel="noopener noreferrer">AUREXIS</a>
              </span>
            </p>
          </section>
        </div>
      </Transition>
    </Teleport>
  </aside>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import ThemeToggle from '@/components/ThemeToggle.vue';
import BrandLogo from '@/components/BrandLogo.vue';
import { useAuthStore } from '@/stores/auth';
import { useChatStore } from '@/stores/chat';
import { useSessionStore } from '@/stores/sessions';

const props = defineProps<{ theme: 'dark' | 'light'; language: 'en' | 'ar' }>();
defineEmits<{ (e: 'toggle-theme'): void; (e: 'set-language', language: 'en' | 'ar'): void }>();

const authStore = useAuthStore();
const chatStore = useChatStore();
const sessionStore = useSessionStore();
const settingsOpen = ref(false);

const recentSessions = computed(() => sessionStore.sessions.slice(0, 4));


const copy = {
  en: {
    tagline: 'Parent assistant', by: 'by', toggle: 'Collapse or expand the sidebar', nav: 'Main navigation',
    newChat: 'New chat', history: 'History', knowledge: 'Knowledge base', recent: 'Recent',
    untitled: 'Untitled conversation', generating: 'Writing an answer…',
    messages: (n: number) => (n === 1 ? '1 message' : `${n} messages`),
    deleteSession: 'Delete conversation', empty: 'Your conversations will appear here.',
    clearChat: 'Clear this chat', settings: 'Settings', logout: 'Sign out', closeSettings: 'Close settings',
    appearance: 'Appearance', light: 'Light', dark: 'Dark',
    language: 'Language', languageHint: 'Interface and suggested questions',
    admin: 'Administrator', parent: 'Parent account',
  },
  ar: {
    tagline: 'مساعد أولياء الأمور', by: 'من', toggle: 'طي الشريط الجانبي أو توسيعه', nav: 'التنقل الرئيسي',
    newChat: 'محادثة جديدة', history: 'السجل', knowledge: 'قاعدة المعرفة', recent: 'الأحدث',
    untitled: 'محادثة بلا عنوان', generating: 'يكتب الإجابة…',
    messages: (n: number) => (n === 1 ? 'رسالة واحدة' : `${n} رسائل`),
    deleteSession: 'حذف المحادثة', empty: 'ستظهر محادثاتك هنا.',
    clearChat: 'مسح هذه المحادثة', settings: 'الإعدادات', logout: 'تسجيل الخروج', closeSettings: 'إغلاق الإعدادات',
    appearance: 'المظهر', light: 'فاتح', dark: 'داكن',
    language: 'اللغة', languageHint: 'الواجهة والأسئلة المقترحة',
    admin: 'مسؤول', parent: 'حساب ولي أمر',
  },
} as const;
const t = computed(() => copy[props.language]);

const roleLabel = computed(() =>
  authStore.currentUser?.role === 'admin' ? t.value.admin : t.value.parent
);

const userInitials = computed(() => {
  const name = authStore.currentUser?.username || 'ME';
  return name.slice(0, 2).toUpperCase();
});

const refreshSessions = async () => {
  if (!authStore.isAuthenticated) return;
  try {
    await sessionStore.fetchSessions();
    chatStore.mergeCachedSessionsIntoHistory();
  } catch (error) {
    console.warn('Failed to load conversation history', error);
  }
};

watch(
  () => authStore.isAuthenticated,
  (isAuthenticated) => {
    if (isAuthenticated) refreshSessions();
  },
  { immediate: true }
);

const onNewChat = () => chatStore.handleNewChat();

const onHistory = async () => {
  chatStore.activeNav = 'history';
  sessionStore.showHistorySidebar = !sessionStore.showHistorySidebar;
  if (sessionStore.showHistorySidebar) {
    try {
      await sessionStore.fetchSessions();
      chatStore.mergeCachedSessionsIntoHistory();
    } catch (error: any) {
      alert(error.message);
    }
  }
};

const onSettings = () => {
  if (!authStore.isAdmin) {
    alert('Only administrators can access document management');
    return;
  }
  chatStore.activeNav = 'settings';
  sessionStore.showHistorySidebar = false;
};


const onDeleteRecentSession = async (sessionId: string) => {
  try {
    const deletingCurrent = sessionId === chatStore.sessionId;
    await sessionStore.deleteSession(sessionId);
    if (deletingCurrent) {
      chatStore.handleNewChat();
    }
  } catch (error: any) {
    alert('Failed to delete session: ' + (error?.message || 'Unknown error'));
  }
};
const onLoadSession = async (sessionId: string) => {
  try {
    await chatStore.loadSession(sessionId);
  } catch (error: any) {
    alert('Failed to load session: ' + error.message);
  }
};

const onLogout = () => {
  sessionStore.showHistorySidebar = false;
  authStore.handleLogout();
};

const formatRelativeTime = (value: string) => {
  const timestamp = new Date(value).getTime();
  const locale = props.language === 'ar' ? 'ar' : 'en';
  const rtf = new Intl.RelativeTimeFormat(locale, { numeric: 'auto' });
  if (!Number.isFinite(timestamp)) return rtf.format(0, 'second');
  const diffMinutes = Math.max(0, Math.floor((Date.now() - timestamp) / 60000));
  if (diffMinutes < 1) return props.language === 'ar' ? 'الآن' : 'Just now';
  if (diffMinutes < 60) return rtf.format(-diffMinutes, 'minute');
  const diffHours = Math.floor(diffMinutes / 60);
  if (diffHours < 24) return rtf.format(-diffHours, 'hour');
  const diffDays = Math.floor(diffHours / 24);
  if (diffDays < 7) return rtf.format(-diffDays, 'day');
  return new Date(value).toLocaleDateString(locale, { month: 'short', day: 'numeric' });
};
</script>
