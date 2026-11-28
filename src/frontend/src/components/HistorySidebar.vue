<template>
  <div v-if="sessionStore.showHistorySidebar" class="history-backdrop" @click.self="closeHistory">
    <aside class="history-sidebar" :dir="language === 'ar' ? 'rtl' : 'ltr'" :lang="language">
      <div class="history-header">
        <h2>{{ t.title }}</h2>
        <button type="button" class="close-btn" :aria-label="t.close" @click="closeHistory">
          <i class="fa-solid fa-xmark" aria-hidden="true"></i>
        </button>
      </div>

      <div class="history-summary">
        <span><strong>{{ sessionStore.sessions.length }}</strong> {{ t.count(sessionStore.sessions.length) }}</span>
        <button type="button" @click="refreshSessions">
          <i class="fa-solid fa-rotate" :class="{ 'fa-spin': refreshing }" aria-hidden="true"></i>
          {{ t.refresh }}
        </button>
      </div>

      <label class="history-search">
        <i class="fa-solid fa-magnifying-glass" aria-hidden="true"></i>
        <input v-model="search" type="search" :placeholder="t.search" :aria-label="t.search" />
      </label>

      <div class="history-list">
        <div v-if="sessionStore.sessions.length === 0" class="empty-history">
          <span class="empty-icon"><i class="fa-regular fa-comments" aria-hidden="true"></i></span>
          <h3>{{ t.emptyTitle }}</h3>
          <p>{{ t.emptyText }}</p>
        </div>

        <article
          v-for="session in filteredSessions"
          :key="session.session_id"
          :class="['history-item', { active: session.session_id === chatStore.sessionId }]"
        >
          <button type="button" class="session-body" @click="onLoadSession(session.session_id)">
            <span class="session-state-dot" aria-hidden="true"></span>
            <span class="session-info">
              <strong class="session-title">{{ session.title || t.untitled }}</strong>
              <span class="session-meta">
                <span>{{ t.messages(session.message_count) }}</span>
                <span v-if="session.isStreaming" class="session-status">{{ t.generating }}</span>
                <span>{{ formatDate(session.updated_at) }}</span>
              </span>
            </span>
          </button>
          <button
            type="button"
            class="history-delete-btn"
            :title="t.delete"
            :aria-label="t.delete"
            @click.stop="onDeleteSession(session.session_id)"
          >
            <i class="fa-regular fa-trash-can" aria-hidden="true"></i>
          </button>
        </article>
      </div>
    </aside>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue';
import { useChatStore } from '@/stores/chat';
import { useSessionStore } from '@/stores/sessions';

const props = withDefaults(defineProps<{ language?: 'en' | 'ar' }>(), { language: 'ar' });

const copy = {
  en: {
    title: 'History', close: 'Close conversation history', refresh: 'Refresh',
    count: (n: number) => (n === 1 ? 'conversation' : 'conversations'),
    search: 'Search conversations', emptyTitle: 'No conversations yet',
    emptyText: 'Every conversation you start is kept here, newest first.',
    untitled: 'Untitled conversation', generating: 'Writing an answer…', delete: 'Delete conversation',
    messages: (n: number) => (n === 1 ? '1 message' : `${n} messages`),
  },
  ar: {
    title: 'السجل', close: 'إغلاق سجل المحادثات', refresh: 'تحديث',
    count: (n: number) => (n === 1 ? 'محادثة' : 'محادثات'),
    search: 'ابحث في المحادثات', emptyTitle: 'لا توجد محادثات بعد',
    emptyText: 'كل محادثة تبدؤها تُحفظ هنا، الأحدث أولًا.',
    untitled: 'محادثة بلا عنوان', generating: 'يكتب الإجابة…', delete: 'حذف المحادثة',
    messages: (n: number) => (n === 1 ? 'رسالة واحدة' : `${n} رسائل`),
  },
} as const;
const t = computed(() => copy[props.language]);

const chatStore = useChatStore();
const sessionStore = useSessionStore();
const refreshing = ref(false);
const search = ref('');
const filteredSessions = computed(() => {
  const query = search.value.trim().toLocaleLowerCase();
  return query ? sessionStore.sessions.filter((session) =>
    (session.title || '').toLocaleLowerCase().includes(query)
  ) : sessionStore.sessions;
});

const closeHistory = () => {
  sessionStore.showHistorySidebar = false;
  if (chatStore.activeNav === 'history') {
    chatStore.activeNav = 'newChat';
  }
};

const refreshSessions = async () => {
  refreshing.value = true;
  try {
    await sessionStore.fetchSessions();
    chatStore.mergeCachedSessionsIntoHistory();
  } catch (error: any) {
    alert(error.message);
  } finally {
    refreshing.value = false;
  }
};

const onLoadSession = async (sessionId: string) => {
  try {
    await chatStore.loadSession(sessionId);
  } catch (error: any) {
    alert('Failed to load session: ' + error.message);
  }
};

const onDeleteSession = async (sessionId: string) => {
  if (chatStore.streamingSessionId === sessionId) {
    alert('This session is still generating a response. Stop it or wait for it to finish before deleting.');
    return;
  }

  const sessionLabel = sessionStore.sessions.find((session) => session.session_id === sessionId)?.title || sessionId;
  if (!confirm('Delete session "' + sessionLabel + '"?')) {
    return;
  }

  try {
    await sessionStore.deleteSession(sessionId);
    delete chatStore.messagesBySession[sessionId];
    if (chatStore.sessionId === sessionId) {
      chatStore.handleNewChat();
    } else {
      chatStore.mergeCachedSessionsIntoHistory();
    }
  } catch (error: any) {
    alert('Failed to delete session: ' + error.message);
  }
};

const formatDate = (value: string) => {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return props.language === 'ar' ? 'الآن' : 'Just now';
  return new Intl.DateTimeFormat(props.language === 'ar' ? 'ar-EG' : 'en-US', {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  }).format(date);
};
</script>
