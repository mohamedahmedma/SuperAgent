<template>
  <div :class="['chat-workspace', { 'advanced-mode': showAdvanced }]">
    <section class="chat-area" :dir="language === 'ar' ? 'rtl' : 'ltr'" :lang="language">
      <h1 class="sr-only">{{ sessionTitle }}</h1>

      <div v-if="chatStore.messages.length === 0" ref="servicesRef" class="services-float">
        <button
         
          type="button"
          class="services-launcher"
          :aria-expanded="servicesOpen"
          aria-controls="school-services-popover"
          @click="servicesOpen = !servicesOpen"
        >
          <span class="services-launcher__orb" aria-hidden="true"><i class="fa-solid fa-table-cells-large"></i></span>
          <span class="services-launcher__label">{{ ui.servicesTitle }}</span>
          <i :class="['fa-solid fa-chevron-down services-caret', { open: servicesOpen }]" aria-hidden="true"></i>
        </button>

        <Transition name="services-pop">
          <aside v-if="servicesOpen" id="school-services-popover" class="parent-services" :aria-label="ui.servicesTitle">
            <div class="parent-services-hero">
              <span class="parent-services-mark" aria-hidden="true"><BrandLogo size="lg" /></span>
              <span>
                <h2>{{ ui.assistantTitle }}</h2>
                <p>{{ ui.assistantDescription }}</p>
              </span>
            </div>
            <div class="parent-services-list">
              <button
                v-for="service in localizedServices"
                :key="service.label"
                type="button"
                class="quick-service"
                @click="useSuggestedQuestion(service.question)"
              >
                <span class="quick-service-icon"><i :class="service.icon" aria-hidden="true"></i></span>
                <span>{{ service.label }}</span>
                <i :class="language === 'ar' ? 'fa-solid fa-chevron-left' : 'fa-solid fa-chevron-right'" aria-hidden="true"></i>
              </button>
            </div>
          </aside>
        </Transition>
      </div>

      <div :class="['chat-container', { 'has-messages': chatStore.messages.length > 0 }]" ref="chatContainerRef" @scroll.passive="onScroll">
        <div v-if="chatStore.messages.length === 0" class="parent-dashboard">
          <WelcomeScreen :language="language" @use-question="useSuggestedQuestion" />

        </div>

        <div v-if="chatStore.isLoadingOlderMessages" class="older-messages-status">
          <i class="fa-solid fa-spinner fa-spin"></i>
          <span>{{ language === 'ar' ? 'جارٍ تحميل الرسائل السابقة…' : 'Loading earlier messages…' }}</span>
        </div>

        <div
          v-else-if="chatStore.messages.length && !chatStore.canLoadOlderMessages && hasPaged"
          class="older-messages-status older-messages-start"
        >
          <span>{{ language === 'ar' ? 'بداية هذه المحادثة' : 'Beginning of this conversation' }}</span>
        </div>

        <MessageItem
          v-for="(msg, index) in chatStore.messages"
          :key="index"
          :msg="msg"
          :msg-index="index"
          :show-advanced="showAdvanced"
          :ref="(el) => { if (el) messageItemRefs[index] = el; }"
          @cite-click="scrollToChunk"
        />
      </div>

      <ChatInput :language="language" />
    </section>

    <KnowledgeContextPanel v-if="showAdvanced" @cite-click="scrollToChunk" />
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUpdate, onMounted, onBeforeUnmount, ref, watch } from 'vue';
import WelcomeScreen from './WelcomeScreen.vue';
import MessageItem from './MessageItem.vue';
import ChatInput from './ChatInput.vue';
import KnowledgeContextPanel from './KnowledgeContextPanel.vue';
import BrandLogo from '@/components/BrandLogo.vue';
import { useChatStore } from '@/stores/chat';
import { useSessionStore } from '@/stores/sessions';

const chatStore = useChatStore();
const sessionStore = useSessionStore();
const props = defineProps<{ language: 'en' | 'ar' }>();
const showAdvanced = computed(() => false);

const localizedContent = {
  en: {
    assistantTitle: 'Your school assistant', assistantDescription: 'Answers and support, whenever you need them.', servicesTitle: 'Quick services',
    services: [
      { icon: 'fa-regular fa-calendar-check', label: 'Attendance', question: 'How can I check my child’s attendance?' },
      { icon: 'fa-solid fa-book-open', label: 'School timetable', question: 'Where can I find the school timetable?' },
      { icon: 'fa-regular fa-credit-card', label: 'School fees', question: 'How can I find information about school fees?' },
      { icon: 'fa-solid fa-people-group', label: 'Contact the school', question: 'Who should I contact for school support?' },
    ],
  },
  ar: {
    assistantTitle: 'مساعد مدرستك', assistantDescription: 'إجابات ودعم وقتما تحتاج إليهما.', servicesTitle: 'خدمات سريعة',
    services: [
      { icon: 'fa-regular fa-calendar-check', label: 'الحضور', question: 'كيف أتحقق من حضور طفلي؟' },
      { icon: 'fa-solid fa-book-open', label: 'جدول المدرسة', question: 'أين أجد جدول المدرسة؟' },
      { icon: 'fa-regular fa-credit-card', label: 'رسوم المدرسة', question: 'كيف أجد معلومات عن رسوم المدرسة؟' },
      { icon: 'fa-solid fa-people-group', label: 'التواصل مع المدرسة', question: 'بمن أتواصل للحصول على دعم المدرسة؟' },
    ],
  },
} as const;
const ui = computed(() => localizedContent[props.language]);
const localizedServices = computed(() => ui.value.services);

const chatContainerRef = ref<HTMLDivElement | null>(null);
const messageItemRefs = ref<any[]>([]);
const servicesOpen = ref(false);
const servicesRef = ref<HTMLDivElement | null>(null);

// The quick-services sheet closes on Escape, on a press outside it, and once a
// service has been chosen.
const onDocumentPointerDown = (event: PointerEvent) => {
  if (servicesOpen.value && servicesRef.value && !servicesRef.value.contains(event.target as Node)) {
    servicesOpen.value = false;
  }
};
const onDocumentKeydown = (event: KeyboardEvent) => {
  if (event.key === 'Escape') servicesOpen.value = false;
};
onMounted(() => {
  document.addEventListener('pointerdown', onDocumentPointerDown);
  document.addEventListener('keydown', onDocumentKeydown);
});
onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', onDocumentPointerDown);
  document.removeEventListener('keydown', onDocumentKeydown);
});

const sessionTitle = computed(() => {
  const session = sessionStore.sessions.find((item) => item.session_id === chatStore.sessionId);
  if (session?.title) return session.title;
  const firstUserMessage = chatStore.messages.find((message) => message.isUser && message.text.trim());
  if (!firstUserMessage) return props.language === 'ar' ? 'محادثة جديدة' : 'New conversation';
  const text = firstUserMessage.text.trim();
  return text.length > 48 ? text.slice(0, 48) + '…' : text;
});

onBeforeUpdate(() => {
  messageItemRefs.value = [];
});

const hasPaged = computed(() => !!chatStore.pagingBySession[chatStore.sessionId]);
const isPrepending = ref(false);
const LOAD_OLDER_THRESHOLD_PX = 120;
let followLatest = true;
let previousScrollTop = 0;
let scrollResizeObserver: ResizeObserver | undefined;

const followBottom = () => {
  if (followLatest && !isPrepending.value) scrollToBottom();
};

const scrollToBottom = () => {
  if (chatContainerRef.value) {
    chatContainerRef.value.scrollTop = chatContainerRef.value.scrollHeight;
    previousScrollTop = chatContainerRef.value.scrollTop;
  }
};

const useSuggestedQuestion = async (question: string) => {
  servicesOpen.value = false;
  chatStore.userInput = question;
  await nextTick();
  document.querySelector<HTMLTextAreaElement>('.chat-input-textarea')?.focus();
};

const onScroll = async () => {
  const container = chatContainerRef.value;
  if (!container || isPrepending.value) return;
  const distanceToBottom = container.scrollHeight - container.clientHeight - container.scrollTop;
  // Reading older messages must win over streaming and keyboard resizing.
  if (container.scrollTop < previousScrollTop - 2) followLatest = false;
  if (distanceToBottom <= 4) followLatest = true;
  previousScrollTop = container.scrollTop;
  if (container.scrollTop > LOAD_OLDER_THRESHOLD_PX) return;
  if (!chatStore.canLoadOlderMessages) return;

  const sessionId = chatStore.sessionId;
  const previousBottomOffset = container.scrollHeight - container.scrollTop;
  isPrepending.value = true;

  try {
    await chatStore.loadOlderMessages(sessionId);
    await nextTick();
    if (chatContainerRef.value && chatStore.sessionId === sessionId) {
      chatContainerRef.value.scrollTop =
        chatContainerRef.value.scrollHeight - previousBottomOffset;
    }
  } catch (error: any) {
    console.warn('Could not load earlier messages:', error?.message || error);
  } finally {
    await nextTick();
    isPrepending.value = false;
    previousScrollTop = chatContainerRef.value?.scrollTop ?? 0;
  }
};

const scrollToChunk = async (msgIndex: number, chunkIndex: number) => {
  const msgItem = messageItemRefs.value[msgIndex];
  if (!msgItem) return;

  msgItem.openReferences();
  await nextTick();

  const chunkEl = document.getElementById('chunk-' + msgIndex + '-' + chunkIndex);
  if (chunkEl) {
    chunkEl.scrollIntoView({ behavior: 'smooth', block: 'center' });
    chunkEl.classList.add('highlight-chunk');
    window.setTimeout(() => chunkEl.classList.remove('highlight-chunk'), 2000);
  }
};

watch(
  () => chatStore.messages,
  () => {
    if (isPrepending.value) return;
    nextTick(followBottom);
  },
  { deep: true }
);

watch(
  () => chatStore.sessionId,
  () => { followLatest = true; nextTick(scrollToBottom); }
);

// Sending a new message intentionally returns to the conversation end.
watch(
  () => chatStore.messages.filter(message => message.isUser).length,
  (count, previous) => {
    if (count > previous && !isPrepending.value) {
      followLatest = true;
      nextTick(scrollToBottom);
    }
  },
);

onMounted(() => {
  scrollToBottom();
  scrollResizeObserver = new ResizeObserver(followBottom);
  if (chatContainerRef.value) {
    scrollResizeObserver.observe(chatContainerRef.value);
    // Late-loading images should only move readers who were already at the end.
    chatContainerRef.value.addEventListener('load', followBottom, true);
  }
});
onBeforeUnmount(() => {
  scrollResizeObserver?.disconnect();
  chatContainerRef.value?.removeEventListener('load', followBottom, true);
});
</script>

<style scoped>
.older-messages-status {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 10px 0 14px;
  font-size: 0.78rem;
  color: var(--faint);
}
.older-messages-start { opacity: 0.7; }
</style>
