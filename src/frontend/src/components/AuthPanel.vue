<template>
  <main class="ax-auth-root" :dir="language === 'ar' ? 'rtl' : 'ltr'" :lang="language">
    <header class="ax-auth-top">
      <a class="ax-brand" href="/" :aria-label="t.home">
        <BrandLogo size="md" on-navy />
        <span class="ax-brand-copy">
          <strong lang="en" dir="ltr">chalkmind</strong>
          <small>{{ t.tagline }}</small>
        </span>
      </a>

      <div class="ax-auth-controls">
        <button class="ax-control" type="button" :lang="language === 'ar' ? 'en' : 'ar'" @click="toggleLanguage">
          <i class="fa-solid fa-language" aria-hidden="true"></i>
          <span>{{ language === 'ar' ? 'English' : 'العربية' }}</span>
        </button>
        <button
          class="ax-control ax-theme"
          type="button"
          :aria-label="theme === 'dark' ? t.toLight : t.toDark"
          :title="theme === 'dark' ? t.toLight : t.toDark"
          @click="$emit('toggle-theme')"
        >
          <i :class="theme === 'dark' ? 'fa-regular fa-sun' : 'fa-regular fa-moon'" aria-hidden="true"></i>
        </button>
      </div>
    </header>

    <section class="ax-auth-shell">
      <div class="ax-hero">
        <span class="ax-hero-crest" aria-hidden="true"><BrandLogo size="xl" on-navy /></span>
        <div class="ax-hero-copy">
          <h1>
            <span>{{ t.headlineA }}</span>
            <span class="ax-muted-words">{{ t.headlineB }}</span>
          </h1>
          <p class="ax-hero-lead">{{ t.lead }}</p>
        </div>
      </div>

      <div class="ax-login-column">
        <div class="ax-login-panel">
          <h2>{{ authMode === 'register' ? t.registerTitle : t.loginTitle }}</h2>

          <div class="ax-tabs" role="tablist" :aria-label="t.modes">
            <button
              type="button"
              role="tab"
              :class="{ active: authMode === 'register' }"
              :aria-selected="authMode === 'register'"
              @click="showRegister"
            >
              {{ t.registerTab }}
            </button>
            <button
              type="button"
              role="tab"
              :class="{ active: authMode === 'login' }"
              :aria-selected="authMode === 'login'"
              @click="showLogin"
            >
              {{ t.loginTab }}
            </button>
          </div>

          <div v-if="authMode === 'register'" class="ax-parent-wrap">
            <WhatsAppLogin :language="language" flow="register" />
          </div>

          <template v-else>
            <p class="ax-description">{{ t.loginLead }}</p>

            <form class="ax-form" @submit.prevent="onSubmit">
              <label>
                <span>{{ t.username }}</span>
                <div class="ax-field">
                  <i class="fa-regular fa-user" aria-hidden="true"></i>
                  <input
                    v-model="authStore.authForm.username"
                    type="text"
                    autocomplete="username"
                    dir="auto"
                    :placeholder="t.usernamePh"
                  />
                </div>
              </label>

              <label>
                <span>{{ t.password }}</span>
                <div class="ax-field">
                  <i class="fa-solid fa-lock" aria-hidden="true"></i>
                  <input
                    v-model="authStore.authForm.password"
                    :type="showPassword ? 'text' : 'password'"
                    autocomplete="current-password"
                    :placeholder="t.passwordPh"
                  />
                  <button
                    class="ax-password-toggle"
                    type="button"
                    :aria-label="showPassword ? t.hidePassword : t.showPassword"
                    :title="showPassword ? t.hidePassword : t.showPassword"
                    @mousedown.prevent
                    @click="showPassword = !showPassword"
                  >
                    <i :class="showPassword ? 'fa-regular fa-eye-slash' : 'fa-regular fa-eye'" aria-hidden="true"></i>
                  </button>
                </div>
              </label>

              <button class="ax-submit" type="submit" :disabled="authStore.authLoading">
                <i v-if="authStore.authLoading" class="fa-solid fa-spinner fa-spin" aria-hidden="true"></i>
                <span>{{ authStore.authLoading ? t.signingIn : t.signIn }}</span>
              </button>
            </form>
          </template>
        </div>

        <ul class="ax-facts">
          <li v-for="fact in t.facts" :key="fact.title">
            <span class="ax-fact-icon"><i :class="fact.icon" aria-hidden="true"></i></span>
            <span>
              <strong>{{ fact.title }}</strong>
              <small>{{ fact.text }}</small>
            </span>
          </li>
        </ul>
      </div>
    </section>

    <footer class="ax-auth-footer">
      <span lang="en" dir="ltr">Powered by
        <a href="https://aurexis.cc/" target="_blank" rel="noopener noreferrer">AUREXIS</a>
      </span>
    </footer>
  </main>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue';
import BrandLogo from '@/components/BrandLogo.vue';
import WhatsAppLogin from '@/components/WhatsAppLogin.vue';
import { useAuthStore } from '@/stores/auth';

const props = defineProps<{ theme: 'dark' | 'light'; language: 'en' | 'ar' }>();
const emit = defineEmits<{ (e: 'toggle-theme'): void; (e: 'set-language', language: 'en' | 'ar'): void }>();

const authStore = useAuthStore();

const authMode = ref<'register' | 'login'>('register');

const copy = {
  en: {
    home: 'Chalkmind home', tagline: 'Parent assistant',
    toLight: 'Switch to light mode', toDark: 'Switch to dark mode',
    headlineA: 'Your child’s school day,', headlineB: 'one question away.',
    lead: 'Sign up with the WhatsApp number the school holds for you, then ask about attendance, grades and the timetable, any time.',
    facts: [
      { icon: 'fa-solid fa-graduation-cap', title: 'Grades and attendance', text: 'Read live from the school’s own register.' },
      { icon: 'fa-solid fa-language', title: 'Arabic or English', text: 'Ask in whichever language you prefer.' },
      { icon: 'fa-brands fa-whatsapp', title: 'WhatsApp sign-in', text: 'The number registered at school is your key.' },
    ],
    modes: 'Account access',
    registerTitle: 'Create your parent account', loginTitle: 'Sign in',
    registerTab: 'New parent', loginTab: 'Sign in',
    loginLead: 'Use the username and password for your account.',
    username: 'Username', usernamePh: 'Your username',
    password: 'Password', passwordPh: 'Your password',
    showPassword: 'Show password', hidePassword: 'Hide password',
    signIn: 'Sign in', signingIn: 'Signing in…',
    poweredBy: 'by',
  },
  ar: {
    home: 'الصفحة الرئيسية لـ Chalkmind', tagline: 'مساعد أولياء الأمور',
    toLight: 'التبديل إلى الوضع الفاتح', toDark: 'التبديل إلى الوضع الداكن',
    headlineA: 'يوم طفلك في المدرسة،', headlineB: 'على بُعد سؤال.',
    lead: 'سجّل برقم واتساب المسجّل لدى المدرسة، ثم اسأل عن الحضور والدرجات وجدول الحصص في أي وقت.',
    facts: [
      { icon: 'fa-solid fa-graduation-cap', title: 'الدرجات والحضور', text: 'مباشرة من سجلات المدرسة.' },
      { icon: 'fa-solid fa-language', title: 'بالعربية أو الإنجليزية', text: 'اسأل باللغة التي تفضّلها.' },
      { icon: 'fa-brands fa-whatsapp', title: 'الدخول عبر واتساب', text: 'رقمك المسجّل لدى المدرسة هو مفتاحك.' },
    ],
    modes: 'الوصول إلى الحساب',
    registerTitle: 'أنشئ حساب ولي الأمر', loginTitle: 'تسجيل الدخول',
    registerTab: 'ولي أمر جديد', loginTab: 'تسجيل الدخول',
    loginLead: 'استخدم اسم المستخدم وكلمة المرور الخاصين بحسابك.',
    username: 'اسم المستخدم', usernamePh: 'اسم المستخدم',
    password: 'كلمة المرور', passwordPh: 'كلمة المرور',
    showPassword: 'إظهار كلمة المرور', hidePassword: 'إخفاء كلمة المرور',
    signIn: 'دخول', signingIn: 'جارٍ الدخول…',
    poweredBy: 'من',
  },
} as const;
const t = computed(() => copy[props.language]);
const showPassword = ref(false);

const toggleLanguage = () => {
  emit('set-language', props.language === 'ar' ? 'en' : 'ar');
};

const showRegister = () => {
  authMode.value = 'register';
};

const showLogin = () => {
  authStore.resetWhatsApp();
  authMode.value = 'login';
};

const onSubmit = async () => {
  try {
    await authStore.handleAuthSubmit();
  } catch (error: any) {
    alert(error.message);
  }
};
</script>
