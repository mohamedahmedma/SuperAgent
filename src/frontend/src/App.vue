<template>
  <AuthPanel
    v-if="!authStore.isAuthenticated"
    :theme="theme"
    :language="language"
    @toggle-theme="toggleTheme"
    @set-language="setLanguage"
  />

  <div
    v-else
    class="app-page"
    :class="{ 'desktop-sidebar-collapsed': desktopSidebarCollapsed || isTabletRail, 'is-tablet-rail': isTabletRail }"
  >
    <!-- Phones and portrait tablets: the blazer top bar. Menu at the start, the crest in
         the middle of the start group, a new conversation at the end. -->
    <header class="cm-topbar">
      <button
        class="cm-topbar-btn cm-topbar-menu"
        type="button"
        :aria-label="shellCopy.openMenu"
        :aria-expanded="mobileSidebarOpen"
        @click="openMobileSidebar"
      >
        <i class="fa-solid fa-bars" aria-hidden="true"></i>
      </button>
      <span class="cm-topbar-brand">
        <BrandLogo size="sm" on-navy />
        <span class="cm-topbar-copy">
          <strong lang="en" dir="ltr">chalkmind</strong>
          <small>{{ shellCopy.tagline }}</small>
        </span>
      </span>
      <button
        class="cm-topbar-btn"
        type="button"
        :aria-label="shellCopy.newChat"
        :title="shellCopy.newChat"
        @click="startNewChat"
      >
        <i class="fa-regular fa-pen-to-square" aria-hidden="true"></i>
      </button>
    </header>

    <div class="app-wrapper">
      <div
        class="mobile-sidebar-shell"
        :class="{ 'is-open': mobileSidebarOpen }"
      >
        <Sidebar :theme="theme" :language="language" @toggle-theme="toggleTheme" @set-language="setLanguage" />
      </div>

      <button
        v-if="mobileSidebarOpen"
        class="mobile-sidebar-backdrop"
        type="button"
        :aria-label="shellCopy.closeMenu"
        @click="closeMobileSidebar"
      ></button>

      <button
        class="desktop-sidebar-toggle"
        type="button"
        :aria-expanded="!desktopSidebarCollapsed"
        :aria-label="desktopSidebarCollapsed ? shellCopy.openSidebar : shellCopy.closeSidebar"
        @click="toggleDesktopSidebar"
      >
        <span class="ax-sidebar-glyph" aria-hidden="true"></span>
      </button>

      <main class="main-content">
        <DocumentSettings v-if="chatStore.activeNav === 'settings'" />
        <HistorySidebar :language="language" />
        <ChatArea v-show="chatStore.activeNav !== 'settings'" :language="language" />
      </main>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch, type WatchStopHandle } from 'vue';
import Sidebar from '@/components/Sidebar.vue';
import BrandLogo from '@/components/BrandLogo.vue';
import AuthPanel from '@/components/AuthPanel.vue';
import HistorySidebar from '@/components/HistorySidebar.vue';
import ChatArea from '@/components/Chat/ChatArea.vue';
import DocumentSettings from '@/components/Documents/DocumentSettings.vue';
import { useAuthStore } from '@/stores/auth';
import { useChatStore } from '@/stores/chat';
import { useSessionStore } from '@/stores/sessions';
import { installMobileChatViewport } from '@/aurexis-mobile-keyboard';

const authStore = useAuthStore();
const chatStore = useChatStore();
const sessionStore = useSessionStore();

// Keep auth forms and document settings on their normal scrolling layout.
let releaseChatViewport: (() => void) | undefined;
let stopChatViewportWatch: WatchStopHandle | undefined;
onMounted(() => {
  stopChatViewportWatch = watch(
    () => authStore.isAuthenticated && chatStore.activeNav !== 'settings',
    (enabled) => {
      releaseChatViewport?.();
      releaseChatViewport = enabled ? installMobileChatViewport() : undefined;
    },
    { immediate: true, flush: 'post' },
  );
});
onUnmounted(() => {
  stopChatViewportWatch?.();
  releaseChatViewport?.();
});

type Theme = 'dark' | 'light';
const themeStorageKey = 'chalkmind-theme';
const storedTheme = localStorage.getItem(themeStorageKey);
// Light is Chalkmind's default (a parent's phone, in daylight); a stored choice wins.
const theme = ref<Theme>(storedTheme === 'light' ? 'light' : 'dark');
type Language = 'en' | 'ar';
const languageStorageKey = 'chalkmind-language';
// Arabic is the default; English only when the parent chose it.
const language = ref<Language>(localStorage.getItem(languageStorageKey) === 'en' ? 'en' : 'ar');

const applyTheme = (nextTheme: Theme) => {
  document.documentElement.dataset.theme = nextTheme;
  document.documentElement.style.colorScheme = nextTheme;
  localStorage.setItem(themeStorageKey, nextTheme);
};

const applyLanguage = (nextLanguage: Language) => {
  document.documentElement.lang = nextLanguage;
  // Arabic reads right to left, and the whole shell mirrors with it.
  document.documentElement.dir = nextLanguage === 'ar' ? 'rtl' : 'ltr';
  localStorage.setItem(languageStorageKey, nextLanguage);
};

const setLanguage = (nextLanguage: Language) => { language.value = nextLanguage; };

const shellCopyByLanguage = {
  en: {
    tagline: 'Parent assistant', openMenu: 'Open menu', closeMenu: 'Close menu',
    newChat: 'New chat', openSidebar: 'Open sidebar', closeSidebar: 'Close sidebar',
  },
  ar: {
    tagline: 'مساعد أولياء الأمور', openMenu: 'فتح القائمة', closeMenu: 'إغلاق القائمة',
    newChat: 'محادثة جديدة', openSidebar: 'فتح الشريط الجانبي', closeSidebar: 'إغلاق الشريط الجانبي',
  },
} as const;
const shellCopy = computed(() => shellCopyByLanguage[language.value]);

const startNewChat = () => {
  chatStore.handleNewChat();
  mobileSidebarOpen.value = false;
};

const toggleTheme = () => {
  const nextTheme: Theme = theme.value === 'dark' ? 'light' : 'dark';
  type ViewTransitionDocument = Document & {
    startViewTransition?: (update: () => void) => { finished: Promise<unknown> };
  };
  const startViewTransition = (document as ViewTransitionDocument).startViewTransition?.bind(document);
  if (!startViewTransition || window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    theme.value = nextTheme;
    return;
  }
  document.documentElement.classList.add('aurexis-theme-transition');
  const transition = startViewTransition(() => { theme.value = nextTheme; });
  transition.finished.finally(() => {
    document.documentElement.classList.remove('aurexis-theme-transition');
  });
};

watch(theme, applyTheme, { immediate: true });
watch(language, applyLanguage, { immediate: true });

watch(
  () => authStore.currentUser?.username || null,
  (username, previousUsername) => {
    if (username === previousUsername) return;
    chatStore.resetWorkspace();
    sessionStore.$reset();
  }
);

const handleUnauthorized = () => {
  authStore.handleLogout();
  alert('Your session has expired, please log in again');
};

// Tokens another tab renews or revokes are adopted here, so two tabs are one session.
let stopWatchingOtherTabs: (() => void) | undefined;

onMounted(async () => {
  window.addEventListener('unauthorized', handleUnauthorized);
  stopWatchingOtherTabs = authStore.watchOtherTabs();
  // Whatever storage holds, renewed first if it has gone stale: a parent who reopens the
  // app days later is signed in, not signed out.
  await authStore.restoreSession();
});

onUnmounted(() => {
  window.removeEventListener('unauthorized', handleUnauthorized);
  stopWatchingOtherTabs?.();
});

const mobileSidebarOpen = ref(false);

const openMobileSidebar = () => {
  mobileSidebarOpen.value = true;
};

const closeMobileSidebar = () => {
  mobileSidebarOpen.value = false;
};

// Three layouts: laptop and up (≥1200) has the full sidebar and lets it collapse;
// a landscape tablet (900–1199) always gets the icon rail; below 900 the sidebar is
// a drawer. The width is tracked here so the class and the logo toggle agree.
const viewportWidth = ref(window.innerWidth);
const onViewportResize = () => { viewportWidth.value = window.innerWidth; };
onMounted(() => window.addEventListener('resize', onViewportResize, { passive: true }));
onUnmounted(() => window.removeEventListener('resize', onViewportResize));
const isTabletRail = computed(() => viewportWidth.value >= 900 && viewportWidth.value < 1200);

const desktopSidebarCollapsed = ref(
  localStorage.getItem('aurexis-desktop-sidebar-collapsed') === '1'
);

const toggleDesktopSidebar = () => {
  desktopSidebarCollapsed.value = !desktopSidebarCollapsed.value;
  localStorage.setItem(
    'aurexis-desktop-sidebar-collapsed',
    desktopSidebarCollapsed.value ? '1' : '0'
  );
};

// AUREXIS_HISTORY_MOBILE_DRAWER_SYNC_V11
watch(
  () => sessionStore.showHistorySidebar,
  (isOpen) => {
    if (isOpen) {
      mobileSidebarOpen.value = false;
    }
  }
);

// AUREXIS_KNOWLEDGE_MOBILE_DRAWER_SYNC_V11_1
watch(
  () => chatStore.activeNav,
  (activeNav) => {
    if (activeNav === 'settings') {
      mobileSidebarOpen.value = false;
    }
  }
);

// AUREXIS_LOGO_TOGGLE_V11_10
const handleAurexisDesktopLogoToggle = (event: MouseEvent) => {
  if (window.innerWidth < 1200) return;

  const target = event.target as HTMLElement | null;
  if (!target) return;

  const header = target.closest('.sidebar .sidebar-header');
  if (!header) return;

  event.preventDefault();
  event.stopPropagation();

  toggleDesktopSidebar();
};

onMounted(() => {
  document.addEventListener(
    'click',
    handleAurexisDesktopLogoToggle,
    true
  );
});

onUnmounted(() => {
  document.removeEventListener(
    'click',
    handleAurexisDesktopLogoToggle,
    true
  );
});
</script>
