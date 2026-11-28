<template>
  <!-- This admin screen is written in English only, so it keeps an English reading
       direction even when the rest of the app is in Arabic. -->
  <div class="settings-panel" dir="ltr" lang="en">
    <header class="settings-header">
      <div>
        <h1>Knowledge base</h1>
        <p>The documents Chalkmind answers from. Upload each entry in Arabic and English so parents are answered in their own language.</p>
      </div>
      <button
        type="button"
        class="settings-refresh-btn"
        :disabled="documentStore.documentsLoading"
        @click="onRefresh"
      >
        <i class="fa-solid fa-rotate" :class="{ 'fa-spin': documentStore.documentsLoading }" aria-hidden="true"></i>
        Refresh
      </button>
    </header>

    <section class="settings-stats" aria-label="Knowledge base summary">
      <article>
        <span>Entries</span>
        <strong>{{ documentStore.pairs.length }}</strong>
        <small>{{ pairedCount }} in both languages</small>
      </article>
      <article>
        <span>Searchable chunks</span>
        <strong>{{ totalChunks.toLocaleString() }}</strong>
        <small>Passages Chalkmind can quote</small>
      </article>
      <article>
        <span>Index</span>
        <strong :class="['stat-status', { busy: documentStore.documentsLoading || documentStore.isUploading }]">{{ documentStore.documentsLoading ? 'Syncing' : 'Ready' }}</strong>
        <small>{{ documentStore.isUploading ? 'Processing a new document' : 'Connected' }}</small>
      </article>
      <article>
        <span>Formats</span>
        <strong>4</strong>
        <small>PDF, Word, Excel, HTML</small>
      </article>
    </section>

    <div class="settings-grid">
      <section class="documents-section">
        <div class="documents-section-head">
          <div>
            <h2>All documents</h2>
            <p>{{ filteredPairs.length }} {{ filteredPairs.length === 1 ? 'entry' : 'entries' }}, {{ pairedCount }} in both languages</p>
          </div>
          <label class="document-search">
            <i class="fa-solid fa-magnifying-glass" aria-hidden="true"></i>
            <input v-model="searchQuery" type="search" placeholder="Search by title or file name" aria-label="Search documents" />
          </label>
        </div>

        <div v-if="documentStore.documentsLoading" class="loading-indicator">
          <span class="loading-orb"><i class="fa-solid fa-spinner fa-spin"></i></span>
          <strong>Syncing knowledge base</strong>
          <p>Reading documents and passage counts.</p>
        </div>

        <div v-else-if="filteredPairs.length === 0" class="empty-documents">
          <span class="empty-icon"><i class="fa-regular fa-folder-open"></i></span>
          <h3>{{ searchQuery ? 'No matching documents' : 'Your knowledge base is empty' }}</h3>
          <p>{{ searchQuery ? 'Try another word from the title or file name.' : 'Upload a first entry with the form beside this list.' }}</p>
        </div>

        <div v-else class="documents-list">
          <DocumentPairItem
            v-for="pair in filteredPairs"
            :key="pair.pair_id || pair.filename_en || pair.filename_ar"
            :pair="pair"
          />
        </div>
      </section>

      <UploadSection />
    </div>

    <!-- Mounted here rather than inside the row so the panel is not clipped by the
         row's own overflow, and so only one can ever be open. -->
    <ChunkInspector v-if="documentStore.inspecting" />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue';
import UploadSection from './UploadSection.vue';
import DocumentPairItem from './DocumentPairItem.vue';
import ChunkInspector from './ChunkInspector.vue';
import { useDocumentStore } from '@/stores/documents';

const documentStore = useDocumentStore();
const searchQuery = ref('');

const totalChunks = computed(() => documentStore.documents.reduce(
  (total, document) => total + Number(document.chunk_count || 0),
  0
));

// Searches the title and BOTH filenames: an admin looking for the Arabic version by
// its own name should not have to know what the entry was titled.
const filteredPairs = computed(() => {
  const query = searchQuery.value.trim().toLowerCase();
  if (!query) return documentStore.pairs;
  return documentStore.pairs.filter((pair) =>
    [pair.title, pair.filename_ar, pair.filename_en]
      .some((field) => (field || '').toLowerCase().includes(query))
  );
});

const pairedCount = computed(() => documentStore.pairs.filter((pair) => pair.paired).length);

const onRefresh = async () => {
  try {
    // Both: the pair list drives the UI, and `documents` still feeds the chunk-count
    // stat and the delete-job bookkeeping keyed by filename.
    await Promise.all([documentStore.loadPairs(), documentStore.loadDocuments()]);
  } catch (error: any) {
    alert(error.message);
  }
};

onMounted(onRefresh);

onUnmounted(() => {
  documentStore.stopAllDeleteJobPolling();
});
</script>
