<template>
  <div class="app-shell">
    
        <header class="page-header">
      <div>
        <div class="page-header-title">HyperDL</div>
        <div class="page-header-sub">Media downloader</div>
      </div>
      <div style="display: flex; align-items: center; gap: 8px; flex-shrink: 0;">
        <span class="badge-pill offline soft-fade-in" v-if="!isOnline">
          <Icons name="wifi-off" :size="11" />
          Offline
        </span>
        <div v-else style="display: flex; align-items: center; gap: 6px;">
          <span class="badge-pill active" @click="onVersionClick" style="cursor: pointer; user-select: none;">
            {{ sysInfo.version || 'v1.3.65' }}
            <Icons v-if="isVaultActive" name="lock" :size="11" style="margin-left: 4px; color: #a1a1aa;" />
          </span>
        </div>
      </div>
    </header>

        <div style="padding: 10px 16px 0 16px; background: var(--bg);">
      <div class="tabs-control">
        <button
          class="tab-btn"
          :class="{ active: activeTab === 'download' }"
          @click="switchTab('download')"
        >
          <Icons name="download" :size="14" />
          <span>Downloader</span>
        </button>
        <button
          class="tab-btn"
          :class="{ active: activeTab === 'cookies' }"
          @click="switchTab('cookies')"
        >
          <Icons name="settings" :size="14" />
          <span>Cookies</span>
        </button>
        <button
          class="tab-btn"
          :class="{ active: activeTab === 'console' }"
          @click="switchTab('console')"
        >
          <Icons name="info" :size="14" />
          <span>Console</span>
        </button>
        <button
          v-if="isVaultActive"
          class="tab-btn soft-fade-in"
          :class="{ active: activeTab === 'vault' }"
          @click="switchTab('vault')"
        >
          <Icons name="lock" :size="14" />
          <span>Vault</span>
        </button>
      </div>
    </div>

    <main
      ref="contentArea"
      class="content-area"
      @scroll.passive="onContentScroll"
    >

      <div class="tab-pane">
        
                <section class="md3-card" style="margin-top: 4px;">
          <div style="display: flex; align-items: center; justify-content: space-between; margin-bottom: 12px;">
            <span style="font-size: 13px; font-weight: 600; color: var(--on-surface);">New download</span>
            <span class="badge-pill" :class="{ active: detectedPlatform.name !== 'Direct link' }" style="font-size: 10px;">
              <Icons :name="detectedPlatform.id" :size="12" />
              <span>{{ detectedPlatform.name }}</span>
            </span>
          </div>

          <div v-if="!isOnline" class="offline-notice-box rise-in">
            <Icons name="wifi-off" :size="14" style="color: var(--error); flex-shrink: 0;" />
            <div style="flex: 1;">
              <strong style="color: var(--on-surface);">No internet connection:</strong>
              Connect to Wi-Fi or mobile data to start downloads.
            </div>
          </div>

                    <div class="text-input-wrapper">
            <input
              ref="urlInput"
              type="url"
              class="text-input"
              v-model="url"
              placeholder="Paste media link here..."
              enterkeyhint="go"
              @input="onUrlInput"
              @paste="onPasteInput"
              @keydown.enter.prevent="startDownload"
            />
            <transition name="action-rise" mode="out-in">
              <button
                v-if="url"
                key="clear"
                class="btn btn-icon"
                style="background: transparent; border: none; width: 28px; height: 28px; flex-shrink: 0;"
                @click="url = ''"
                title="Clear"
              >
                ✕
              </button>
              <button
                v-else
                key="paste"
                class="btn btn-secondary paste-btn"
                style="padding: 6px 10px; font-size: 11px; margin-left: 4px; flex-shrink: 0; white-space: nowrap; border-radius: 8px;"
                @click="pasteClipboard"
              >
                <Icons name="clipboard" :size="13" />
                Paste
              </button>
            </transition>
          </div>

          <div v-if="detectedClipUrl" class="clip-sniffer-banner">
            <div class="clip-sniffer-icon">
              <Icons name="clipboard" :size="13" />
            </div>
            <div class="clip-sniffer-content">
              <div class="clip-sniffer-title">Media link detected</div>
              <div class="clip-sniffer-url">{{ formatTruncatedUrl(detectedClipUrl) }}</div>
            </div>
            <div class="clip-sniffer-actions">
              <button class="btn btn-primary clip-action-btn" @click="applyClipUrl(true)" title="Download">
                <Icons name="download" :size="10" />
                <span>Go</span>
              </button>
              <button class="btn btn-secondary clip-action-btn" @click="applyClipUrl(true, 'audio')" title="Download audio">
                <Icons name="music" :size="10" />
                <span>Audio</span>
              </button>
              <button class="btn btn-secondary clip-action-btn" @click="applyClipUrl(false)">
                <span>Paste</span>
              </button>
              <button class="btn btn-icon clip-dismiss-btn" @click="dismissClipUrl" title="Dismiss">
                <Icons name="close" :size="12" />
              </button>
            </div>
          </div>

          <div v-if="detectedPlatform.id === 'instagram'" class="platform-notice-box rise-in">
            <Icons name="info" :size="14" style="color: var(--secondary); margin-top: 1px;" />
            <div style="flex: 1;">
              <span style="font-weight: 600; color: var(--on-surface);">Meta Anti-Bot:</span>
              Most Instagram posts work without cookies. If a download fails, session cookies in the
              <button @click="switchTab('cookies')" style="color: var(--primary); text-decoration: underline; font-weight: 600; background: none; border: none; padding: 0; cursor: pointer; font-size: inherit;">Cookies tab</button> may help.
            </div>
          </div>

                    <div style="margin-top: 14px;">
            <div style="font-size: 11px; color: var(--on-surface-variant); margin-bottom: 6px; font-weight: 500;">
              Format
            </div>
            <div class="chips-row">
              <div
                class="chip-item"
                :class="{ active: selectedFormat === 'video' }"
                @click="selectedFormat = 'video'"
              >
                <Icons name="video" :size="14" />
                <span>Video</span>
              </div>
              <div
                class="chip-item"
                :class="{ active: selectedFormat === 'audio' }"
                @click="selectedFormat = 'audio'"
              >
                <Icons name="music" :size="14" />
                <span>Audio ({{ audioFormat.toUpperCase() }})</span>
              </div>
              <div
                class="chip-item"
                :class="{ active: selectedFormat === 'album' }"
                @click="selectedFormat = 'album'"
              >
                <Icons name="image" :size="14" />
                <span>Photos</span>
              </div>
            </div>

          </div>

          <div v-if="selectedFormat === 'video'" class="rise-in" style="margin-top: 12px;">
            <div style="font-size: 11px; color: var(--on-surface-variant); margin-bottom: 6px; font-weight: 500;">
              Subtitles
            </div>
            <div class="chips-row">
              <div class="chip-item" :class="{ active: subLangs === 'none' }" @click="subLangs = 'none'">
                <span>None</span>
              </div>
              <div class="chip-item" :class="{ active: subLangs === 'id,en' }" @click="subLangs = 'id,en'">
                <span>ID + EN</span>
              </div>
              <div class="chip-item" :class="{ active: subLangs === 'en' }" @click="subLangs = 'en'">
                <span>English</span>
              </div>
              <div class="chip-item" :class="{ active: subLangs === 'id' }" @click="subLangs = 'id'">
                <span>Indonesian</span>
              </div>
            </div>
            <div v-if="probeSubs.length > 0" class="soft-fade-in" style="font-size: 10px; color: var(--on-surface-variant); margin-top: 4px;">
              Available: {{ probeSubs.join(', ') }}
            </div>
          </div>

          <div style="margin-top: 12px;">
            <div style="display: flex; align-items: center; justify-content: space-between; margin-bottom: 6px;">
              <div style="font-size: 11px; color: var(--on-surface-variant); font-weight: 500;">
                Playlist
              </div>
              <label class="md3-switch" style="transform: scale(0.85); transform-origin: right center;">
                <input type="checkbox" :checked="playlistMode" @change="playlistMode = !playlistMode" />
                <span class="md3-switch-track">
                  <span class="md3-switch-thumb"></span>
                </span>
              </label>
            </div>
            <div v-if="playlistMode" class="rise-in" style="display: flex; gap: 8px;">
              <div class="text-input-wrapper" style="flex: 1;">
                <input
                  type="number"
                  class="text-input"
                  v-model="plStart"
                  placeholder="From (1)"
                  min="1"
                  style="text-align: center;"
                />
              </div>
              <div class="text-input-wrapper" style="flex: 1;">
                <input
                  type="number"
                  class="text-input"
                  v-model="plEnd"
                  placeholder="To (all)"
                  min="1"
                  style="text-align: center;"
                />
              </div>
            </div>
            <div v-if="playlistMode" class="soft-fade-in" style="font-size: 10px; color: var(--on-surface-variant); margin-top: 4px;">
              Downloads every item in the range as separate files.
            </div>
          </div>

                    <transition name="action-rise">
                      <div v-if="url.trim() || isProcessing" style="margin-top: 16px; display: flex; gap: 8px;">
            <button
              class="btn btn-primary"
              :class="{ 'btn-offline': !isOnline }"
              style="flex: 3; height: 44px; font-size: 14px;"
              :disabled="!url.trim() || isProcessing"
              @click="startDownload"
            >
              <Icons :name="!isOnline ? 'wifi-off' : isProcessing ? 'refresh' : 'download'" :size="16" />
              <span>{{ !isOnline ? 'Download (Offline)' : isProcessing ? 'Downloading...' : 'Download' }}</span>
            </button>
            <button
              class="btn btn-secondary"
              style="flex: 1; height: 44px; font-size: 13px;"
              :disabled="!url.trim()"
              @click="enqueueCurrent"
              title="Add to queue"
            >
              <Icons name="clipboard" :size="14" />
              <span>Queue</span>
            </button>
                      </div>
                    </transition>
        </section>

                <section v-if="task.status !== 'idle'" class="md3-card task-card-active" :style="{ borderColor: task.status === 'paused' ? 'var(--secondary)' : 'var(--primary)' }">
          <div style="display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; gap: 8px;">
            <div style="display: flex; align-items: center; gap: 8px; min-width: 0; flex: 1;">
              <div class="icon-badge" :class="{ secondary: task.status === 'paused' }">
                <Icons :name="task.status === 'completed' ? 'check' : (task.status === 'paused' ? 'pause' : 'download')" :size="18" />
              </div>
              <div style="min-width: 0; flex: 1;">
                <div style="font-size: 13px; font-weight: 600; color: var(--on-surface);">
                  {{ taskStatusTitle }}
                </div>
                <div style="font-size: 11px; color: var(--on-surface-variant); overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">
                  {{ task.title || task.url || url }}
                </div>
              </div>
            </div>
            <div style="display: flex; align-items: center; gap: 6px; flex-shrink: 0;">
              <span class="badge-pill" :class="{ active: task.status === 'completed', paused: task.status === 'paused' }">
                {{ task.status === 'paused' ? 'Paused' : `${task.percent}%` }}
              </span>

              <template v-if="task.status === 'resolving' || task.status === 'downloading'">
                <button
                  class="btn btn-secondary rise-in"
                  style="padding: 3px 8px; font-size: 11px; height: 26px; gap: 4px;"
                  @click="pauseDownload()"
                  title="Pause download"
                >
                  <Icons name="pause" :size="11" />
                  <span>Pause</span>
                </button>
                <button
                  class="btn btn-secondary rise-in"
                  style="padding: 3px 8px; font-size: 11px; color: var(--error); border-color: rgba(255, 107, 107, 0.3); height: 26px; gap: 4px;"
                  @click="cancelDownload"
                  title="Cancel download"
                >
                  <Icons name="close" :size="11" />
                  <span>Cancel</span>
                </button>
              </template>

              <template v-else-if="task.status === 'paused'">
                <button
                  class="btn btn-primary rise-in"
                  style="padding: 3px 10px; font-size: 11px; height: 26px; gap: 4px;"
                  @click="resumeDownload"
                  title="Resume download"
                >
                  <Icons name="play" :size="11" />
                  <span>Resume</span>
                </button>
                <button
                  class="btn btn-secondary rise-in"
                  style="padding: 3px 8px; font-size: 11px; color: var(--error); border-color: rgba(255, 107, 107, 0.3); height: 26px; gap: 4px;"
                  @click="cancelDownload"
                  title="Cancel download"
                >
                  <Icons name="close" :size="11" />
                  <span>Cancel</span>
                </button>
              </template>

              <button
                v-else-if="task.status === 'completed' || task.status === 'error'"
                class="icon-btn"
                style="width: 26px; height: 26px; font-size: 11px;"
                @click="dismissTask"
                title="Dismiss"
              >
                ✕
              </button>
            </div>
          </div>

          <div class="progress-track">
            <div
              class="progress-fill"
              :class="{ indeterminate: task.status === 'resolving', paused: task.status === 'paused' }"
              :style="{ width: (task.status === 'resolving' ? 100 : task.percent) + '%' }"
            ></div>
          </div>

          <div style="display: flex; justify-content: space-between; font-size: 11px; color: var(--on-surface-variant); margin-top: 8px; font-family: inherit; font-variant-numeric: tabular-nums;">
            <span>{{ formatProgressInfo(task) }}</span>
            <span>{{ formatSpeedInfo(task) }}</span>
          </div>

          <div v-if="task.status === 'paused'" class="rise-in" style="margin-top: 10px; font-size: 12px; background: rgba(255, 183, 77, 0.12); border: 1px solid rgba(255, 183, 77, 0.3); padding: 9px 12px; border-radius: 8px; color: #ffb74d;">
            <div style="display: flex; align-items: center; justify-content: space-between; gap: 8px;">
              <div style="display: flex; align-items: center; gap: 6px; min-width: 0; flex: 1;">
                <Icons name="pause" :size="13" />
                <span style="overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">
                  {{ task.error || 'Download paused. Existing progress is preserved.' }}
                </span>
              </div>
              <button
                class="btn btn-primary"
                style="padding: 4px 12px; font-size: 11px; height: 26px; gap: 4px; flex-shrink: 0;"
                @click="resumeDownload"
              >
                <Icons name="play" :size="11" />
                <span>Resume</span>
              </button>
            </div>
          </div>

          <div v-if="task.status === 'error'" class="rise-in" style="margin-top: 10px; color: var(--error); font-size: 12px; background: var(--error-container); padding: 10px 12px; border-radius: 8px;">
            <div style="display: flex; align-items: flex-start; gap: 8px;">
              <Icons :name="isNetworkError(task.error) ? 'wifi-off' : 'info'" :size="15" style="color: var(--error); flex-shrink: 0; margin-top: 1px;" />
              <div style="font-weight: 500; word-break: break-word; flex: 1;">{{ formatErrorMessage(task.error) }}</div>
            </div>
            <div style="display: flex; gap: 8px; margin-top: 10px;">
              <button
                class="btn btn-primary"
                style="flex: 1; font-size: 11px; padding: 6px 10px; gap: 4px;"
                @click="resumeDownload"
              >
                <Icons name="play" :size="12" />
                Resume
              </button>
              <button
                v-if="isNetworkError(task.error)"
                class="btn btn-secondary"
                style="flex: 1; font-size: 11px; padding: 6px 10px; border-color: rgba(255,255,255,0.15);"
                @click="testConnectivity"
              >
                Check Connection
              </button>
              <button
                v-else-if="(task.error || '').toLowerCase().includes('cookie') || (task.error || '').toLowerCase().includes('instagram')"
                class="btn btn-secondary"
                style="flex: 1; font-size: 11px; padding: 6px 10px; border-color: rgba(255,255,255,0.15);"
                @click="switchTab('cookies')"
              >
                Configure Cookies
              </button>
              <button
                class="btn btn-secondary"
                style="padding: 6px 10px; font-size: 11px; color: var(--error); border-color: rgba(255, 107, 107, 0.3);"
                @click="cancelDownload"
                title="Discard task"
              >
                <Icons name="close" :size="12" />
              </button>
            </div>
          </div>

                    <div v-if="task.status === 'completed'" class="rise-in" style="display: flex; gap: 8px; margin-top: 12px;">
            <button class="btn btn-primary" :disabled="openingPath === task.file_path" style="flex: 1; padding: 8px 12px; font-size: 12px;" @click="openMedia(task.file_path)">
              <Icons name="play" :size="14" />
              {{ openingPath === task.file_path ? 'Opening...' : 'Open media' }}
            </button>
            <button class="btn btn-secondary" :disabled="openingFolder" style="padding: 8px 14px; font-size: 12px;" @click="openMediaFolder">
              <Icons name="folder" :size="14" />
              {{ openingFolder ? 'Opening...' : 'Open folder' }}
            </button>
          </div>
        </section>

        <section v-if="queue.length > 0" class="md3-card rise-in" style="margin-top: 12px;">
          <div style="display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px;">
            <span style="font-size: 13px; font-weight: 600; color: var(--on-surface);">Up next ({{ queue.length }})</span>
            <button class="btn btn-secondary" style="padding: 3px 8px; font-size: 10px; height: 22px;" @click="clearQueue">
              Clear
            </button>
          </div>
          <div style="display: flex; flex-direction: column; gap: 6px;">
            <div
              v-for="(item, idx) in queue"
              :key="item.url + idx"
              class="stagger-in"
              style="display: flex; align-items: center; gap: 8px; min-width: 0;"
            >
              <span class="badge-pill" style="font-size: 10px; flex-shrink: 0;">{{ idx + 1 }}</span>
              <div style="flex: 1; min-width: 0;">
                <div style="font-size: 12px; color: var(--on-surface); white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">{{ formatTruncatedUrl(item.url) }}</div>
                <div style="font-size: 10px; color: var(--on-surface-variant);">{{ item.fmt || 'video' }}</div>
              </div>
              <button class="btn btn-icon" style="background: transparent; border: none; width: 26px; height: 26px; flex-shrink: 0;" @click="removeQueued(item.url)" title="Remove">
                ✕
              </button>
            </div>
          </div>
          <div style="font-size: 10px; color: var(--on-surface-variant); margin-top: 6px;">
            Items download one by one, automatically.
          </div>
        </section>

        <section v-if="failedAttempts.length > 0" class="md3-card rise-in" style="margin-top: 12px; border-color: rgba(255, 107, 107, 0.3);">
          <div style="display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px;">
            <span style="font-size: 13px; font-weight: 600; color: var(--on-surface);">Failed ({{ failedAttempts.length }})</span>
          </div>
          <div style="display: flex; flex-direction: column; gap: 8px;">
            <div
              v-for="item in failedAttempts"
              :key="item.url"
              class="stagger-in"
              style="min-width: 0;"
            >
              <div style="font-size: 12px; color: var(--on-surface); white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">{{ formatTruncatedUrl(item.url) }}</div>
              <div style="font-size: 10px; color: var(--error); white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">{{ item.error }}</div>
              <div style="display: flex; gap: 6px; margin-top: 4px;">
                <button class="btn btn-primary" style="padding: 3px 10px; font-size: 11px; height: 24px;" @click="retryFailed(item)" :disabled="isProcessing">
                  Retry
                </button>
                <button class="btn btn-secondary" style="padding: 3px 10px; font-size: 11px; height: 24px;" @click="dismissFailed(item.url)">
                  Dismiss
                </button>
              </div>
            </div>
          </div>
        </section>

        

        <div class="lib-card rise-in" v-if="historyList.length > 0">
          <div class="lib-head">
            <div>
              <div class="lib-title">Library</div>
              <div class="lib-sub">{{ historyList.length }} item{{ historyList.length === 1 ? '' : 's' }} · {{ formatFileSize(libraryBytes) }}</div>
            </div>
          </div>
          <div class="lib-bar" v-if="libraryBytes > 0">
            <span class="lib-seg video" :style="{ flexGrow: videoBytes }"></span>
            <span class="lib-seg image" :style="{ flexGrow: imageBytes }"></span>
            <span class="lib-seg audio" :style="{ flexGrow: audioBytes }"></span>
          </div>
          <div class="lib-stats">
            <div
              class="lib-stat"
              :class="{ active: selectedCategory === 'video' }"
              @click="selectedCategory = (selectedCategory === 'video' ? 'all' : 'video')"
            >
              <Icons name="video" :size="15" class="lib-stat-icon" />
              <span class="lib-num">{{ videoCount }}</span>
              <span class="lib-lbl"><span class="lib-dot video"></span>Videos</span>
            </div>
            <div
              class="lib-stat"
              :class="{ active: selectedCategory === 'image' }"
              @click="selectedCategory = (selectedCategory === 'image' ? 'all' : 'image')"
            >
              <Icons name="image" :size="15" class="lib-stat-icon" />
              <span class="lib-num">{{ imageCount }}</span>
              <span class="lib-lbl"><span class="lib-dot image"></span>Images</span>
            </div>
            <div
              class="lib-stat"
              :class="{ active: selectedCategory === 'audio' }"
              @click="selectedCategory = (selectedCategory === 'audio' ? 'all' : 'audio')"
            >
              <Icons name="music" :size="15" class="lib-stat-icon" />
              <span class="lib-num">{{ audioCount }}</span>
              <span class="lib-lbl"><span class="lib-dot audio"></span>Audio</span>
            </div>
          </div>
          <div class="lib-plats" v-if="platformBreakdown.length > 1 || selectedPlatform">
            <button
              type="button"
              class="lib-plat"
              v-for="p in platformBreakdown"
              :key="p.name"
              :class="{ active: selectedPlatform === p.name }"
              :aria-pressed="selectedPlatform === p.name"
              :title="selectedPlatform === p.name ? 'Clear platform filter' : 'Filter by ' + p.name"
              @click="togglePlatformFilter(p.name)"
            >
              <span class="lib-plat-name" :title="p.name">{{ p.name }}</span>
              <span class="lib-plat-track"><span class="lib-plat-fill" :style="{ width: p.pct + '%' }"></span></span>
              <span class="lib-plat-size">{{ formatFileSize(p.bytes) }}</span>
            </button>
          </div>
        </div>

        <div style="display: flex; align-items: center; justify-content: space-between; margin-top: 18px; margin-bottom: 8px; min-height: 32px;">
          <template v-if="selectedFiles.size > 0">
            <div class="rise-in" style="display: flex; align-items: center; gap: 8px;">
              <button class="icon-btn" style="width: 28px; height: 28px;" @click="clearSelection" title="Cancel selection">
                <Icons name="close" :size="15" />
              </button>
              <span style="font-size: 13px; font-weight: 600; color: var(--on-surface);">
                {{ selectedFiles.size }} selected
              </span>
            </div>
            <div class="rise-in" style="display: flex; gap: 6px; align-items: center;">
              <button class="btn btn-secondary" style="padding: 4px 8px; font-size: 11px;" @click="toggleSelectAll">
                {{ isAllSelected ? 'Deselect all' : 'Select all' }}
              </button>
              <button class="btn btn-secondary" style="padding: 4px 10px; font-size: 11px; color: var(--error); border-color: rgba(229, 153, 149, 0.35); background: rgba(229, 153, 149, 0.1); gap: 4px;" @click="deleteSelected">
                <Icons name="trash" :size="12" />
                <span>Delete</span>
              </button>
            </div>
          </template>

          <template v-else>
            <div class="section-title" style="margin: 0;">Recent downloads ({{ hasActiveFilter ? filteredHistoryList.length + '/' + historyList.length : historyList.length }})</div>
            <div style="display: flex; gap: 6px; align-items: center;">
              <button class="btn btn-secondary soft-fade-in" style="padding: 4px 8px; font-size: 11px;" v-if="historyList.length > 0" @click="toggleSelectAll">
                Select
              </button>
              <button
                class="btn btn-secondary"
                style="padding: 4px 8px; font-size: 11px; gap: 4px;"
                :disabled="openingFolder"
                @click="openMediaFolder"
                title="Open download folder"
              >
                <Icons name="folder" :size="12" />
              </button>
              <button class="btn btn-secondary" style="padding: 4px 8px; font-size: 11px; gap: 4px;" @click="fetchHistory" title="Refresh list">
                <Icons name="refresh" :size="12" />
              </button>
            </div>
          </template>
        </div>

        <div class="recent-controls-card rise-in" v-if="historyList.length > 0">
          <div class="search-input-box">
            <Icons name="search" :size="14" style="color: var(--on-surface-variant); flex-shrink: 0;" />
            <input
              type="text"
              class="search-input"
              v-model="searchQuery"
              placeholder="Search downloaded media..."
            />
            <button
              v-if="searchQuery"
              class="btn-search-clear"
              @click="searchQuery = ''"
              title="Clear search"
            >
              ✕
            </button>
          </div>

          <div class="filter-chips-row">
            <button
              class="filter-chip"
              :class="{ active: selectedCategory === 'all' }"
              @click="selectedCategory = 'all'"
            >
              All ({{ historyList.length }})
            </button>
            <button
              class="filter-chip"
              :class="{ active: selectedCategory === 'video' }"
              @click="selectedCategory = 'video'"
            >
              <Icons name="video" :size="12" />
              <span>Video ({{ videoCount }})</span>
            </button>
            <button
              class="filter-chip"
              :class="{ active: selectedCategory === 'image' }"
              @click="selectedCategory = 'image'"
            >
              <Icons name="image" :size="12" />
              <span>Image ({{ imageCount }})</span>
            </button>
            <button
              class="filter-chip"
              :class="{ active: selectedCategory === 'audio' }"
              @click="selectedCategory = 'audio'"
            >
              <Icons name="music" :size="12" />
              <span>Audio ({{ audioCount }})</span>
            </button>
            <button
              v-if="selectedPlatform"
              class="filter-chip active soft-fade-in"
              @click="selectedPlatform = ''"
              title="Clear platform filter"
            >
              <span>{{ selectedPlatform }} ✕</span>
            </button>
          </div>

          <div class="filter-chips-row" style="margin-top: 6px;">
            <button
              class="filter-chip"
              :class="{ active: sortOrder === 'newest' }"
              @click="setSortOrder('newest')"
            >
              <span>Newest</span>
            </button>
            <button
              class="filter-chip"
              :class="{ active: sortOrder === 'oldest' }"
              @click="setSortOrder('oldest')"
            >
              <span>Oldest</span>
            </button>
            <button
              class="filter-chip"
              :class="{ active: sortOrder === 'largest' }"
              @click="setSortOrder('largest')"
            >
              <span>Largest</span>
            </button>
            <button
              class="filter-chip"
              :class="{ active: sortOrder === 'name' }"
              @click="setSortOrder('name')"
            >
              <span>Name</span>
            </button>
          </div>
        </div>

        <div class="md3-list-group" v-if="filteredHistoryList.length > 0">
          <div
            v-for="item in filteredHistoryList"
            :key="item.path"
            class="md3-list-row stagger-in"
            :class="{ 'row-selected': selectedFiles.has(item.path) }"
            style="display: flex; align-items: center; gap: 8px;"
          >
            <label class="custom-checkbox" @click.stop>
              <input
                type="checkbox"
                :checked="selectedFiles.has(item.path)"
                @change="toggleSelect(item.path)"
              />
              <span class="checkbox-box">
                <svg v-if="selectedFiles.has(item.path)" viewBox="0 0 24 24" width="12" height="12" stroke="currentColor" stroke-width="3" fill="none">
                  <polyline points="20 6 9 17 4 12"></polyline>
                </svg>
              </span>
            </label>

            <div style="display: flex; align-items: center; gap: 10px; min-width: 0; flex: 1; cursor: pointer;" @click="handleItemClick(item)">
              <div class="icon-badge secondary">
                <Icons :name="getExtIcon(item.ext)" :size="15" />
              </div>
              <div style="min-width: 0; flex: 1;">
                <div style="font-size: 12px; font-weight: 600; color: var(--on-surface); overflow: hidden; white-space: nowrap; display: flex; align-items: center; gap: 6px;">
                  <span style="overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; flex: 1;">{{ cleanDisplayName(item.name) }}</span>
                  <span v-if="albumMap.get(item.path)" style="flex-shrink: 0; font-size: 9px; font-weight: 700; color: var(--on-surface-variant); border: 1px solid var(--outline-variant); border-radius: 999px; padding: 1px 7px; font-variant-numeric: tabular-nums;">{{ albumMap.get(item.path) }}</span>
                </div>
                <div style="font-size: 10px; color: var(--on-surface-variant); font-family: inherit; font-variant-numeric: tabular-nums; margin-top: 1px; line-height: 1.3; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">
                  <span v-if="item.folder" style="color: var(--primary); font-weight: 500;">{{ item.folder }} · </span>{{ item.size }} · {{ (item.ext || '').toLowerCase() }}
                  <span v-if="decodeSourceUrl(item)" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:40%;display:inline-block;vertical-align:bottom;margin-left:6px;opacity:.7;">· {{ decodeSourceUrl(item) }}</span>
                </div>
              </div>
            </div>

            <div v-if="selectedFiles.size === 0" style="display: flex; align-items: center; gap: 6px;">
              <button class="btn btn-icon" :disabled="!decodeSourceUrl(item)" @click.stop="copySourceLink(item)" title="Copy source link">
                <Icons name="copy" :size="14" />
              </button>
              <button v-if="isImageExt(item.ext)" class="btn btn-icon" @click.stop="openPreview(item)" title="Preview image">
                <Icons name="eye" :size="14" />
              </button>
              <button v-else class="btn btn-icon" :disabled="openingPath === item.path" @click.stop="openMedia(item.path)" :title="isVideoExt(item.ext) ? 'Play video' : (isAudioExt(item.ext) ? 'Play audio' : 'Open file')">
                <Icons :name="isVideoExt(item.ext) || isAudioExt(item.ext) ? 'play' : 'external-link'" :size="14" />
              </button>
              <button class="btn btn-icon" style="color: var(--error);" @click.stop="deleteItem(item)" title="Delete">
                <Icons name="trash" :size="14" />
              </button>
            </div>
          </div>
        </div>

        <div v-else-if="historyList.length > 0 && filteredHistoryList.length === 0" class="md3-card soft-fade-in" style="text-align: center; padding: 20px 16px;">
          <div style="font-size: 12px; color: var(--on-surface-variant); margin-bottom: 8px;">
            No media matching {{ activeFilterSummary || 'this filter' }}
          </div>
          <button class="btn btn-secondary" style="padding: 6px 12px; font-size: 11px; margin: 0 auto;" @click="clearSearchAndFilter">
            Clear filter
          </button>
        </div>

        <div v-else class="empty-state soft-fade-in">
          <div class="empty-state-icon">
            <Icons name="folder" :size="26" />
          </div>
          <div class="empty-state-title">Nothing downloaded yet</div>
          <div class="empty-state-text">Paste a link above and it will show up here.</div>
        </div>

        <div class="section-title" style="margin-top: 24px;">Automation & Settings</div>
        <div class="md3-list-group">
          <div class="md3-list-row">
            <div style="display: flex; align-items: center; gap: 12px; min-width: 0; flex: 1;">
              <div class="icon-badge secondary">
                <Icons name="clipboard" :size="18" />
              </div>
              <div>
                <div style="font-size: 13px; font-weight: 600; color: var(--on-surface);">Clipboard monitor</div>
                <div style="font-size: 11px; color: var(--on-surface-variant);">Download supported links automatically when copied</div>
              </div>
            </div>
            <label class="md3-switch">
              <input type="checkbox" :checked="autoDl" @change="toggleAutoDl" />
              <span class="md3-switch-track">
                <span class="md3-switch-thumb"></span>
              </span>
            </label>
          </div>

          <div class="md3-list-row">
            <div style="display: flex; align-items: center; gap: 12px; min-width: 0; flex: 1;">
              <div class="icon-badge secondary">
                <Icons name="info" :size="18" />
              </div>
              <div>
                <div style="font-size: 13px; font-weight: 600; color: var(--on-surface);">Notifications</div>
                <div style="font-size: 11px; color: var(--on-surface-variant);">{{ notifyMode === 'silent' ? 'Silent' : (notifyMode === 'verbose' ? 'Every progress tick' : 'Milestones only') }}</div>
              </div>
            </div>
            <div style="display: flex; gap: 4px; flex-wrap: wrap; justify-content: flex-end;">
              <button
                class="btn"
                :class="notifyMode === 'normal' ? 'btn-primary' : 'btn-secondary'"
                style="padding: 2px 8px; font-size: 10px; height: 22px; border-radius: 6px; font-weight: 600;"
                @click="setNotifyMode('normal')"
              >
                Normal
              </button>
              <button
                class="btn"
                :class="notifyMode === 'verbose' ? 'btn-primary' : 'btn-secondary'"
                style="padding: 2px 8px; font-size: 10px; height: 22px; border-radius: 6px; font-weight: 600;"
                @click="setNotifyMode('verbose')"
              >
                Verbose
              </button>
              <button
                class="btn"
                :class="notifyMode === 'silent' ? 'btn-primary' : 'btn-secondary'"
                style="padding: 2px 8px; font-size: 10px; height: 22px; border-radius: 6px; font-weight: 600;"
                @click="setNotifyMode('silent')"
              >
                Silent
              </button>
              <button
                class="btn btn-secondary"
                style="padding: 2px 8px; font-size: 10px; height: 22px; border-radius: 6px; font-weight: 600;"
                @click="previewNotification()"
              >
                Preview
              </button>
            </div>
          </div>

          <div class="md3-list-row clickable" @click="openMediaFolder">
            <div style="display: flex; align-items: center; gap: 12px; min-width: 0; flex: 1;">
              <div class="icon-badge secondary">
                <Icons name="folder" :size="18" />
              </div>
              <div>
                <div style="font-size: 13px; font-weight: 600; color: var(--on-surface);">Destination folder</div>
                <div style="font-size: 11px; color: var(--on-surface-variant); font-family: inherit;">/Download/HyperDL</div>
              </div>
            </div>
            <Icons name="chevron-right" :size="16" style="color: var(--on-surface-variant);" />
          </div>

          <div class="md3-list-row">
            <div style="display: flex; align-items: center; gap: 12px; min-width: 0; flex: 1;">
              <div class="icon-badge secondary">
                <Icons name="lock" :size="18" />
              </div>
              <div>
                <div style="font-size: 13px; font-weight: 600; color: var(--on-surface); display: flex; align-items: center; gap: 6px;">
                  <span>Private Vault</span>
                  <span v-if="isVaultActive" class="badge-pill active" style="font-size: 9px;">Active</span>
                </div>
                <div style="font-size: 11px; color: var(--on-surface-variant);">
                  {{ isVaultActive ? 'Vault tab unlocked — hidden downloads and watched domains' : 'Route matching links to a hidden, gallery-excluded folder' }}
                </div>
              </div>
            </div>
            <label class="md3-switch">
              <input type="checkbox" :checked="isVaultActive" @change="toggleVaultFromSwitch($event)" />
              <span class="md3-switch-track">
                <span class="md3-switch-thumb"></span>
              </span>
            </label>
          </div>
        </div>

        <div class="storage-card soft-fade-in" v-if="storageStats.free_size || storageStats.media_count > 0">
          <div class="storage-header">
            <div style="display: flex; align-items: center; gap: 8px;">
              <div class="icon-badge secondary" style="width: 28px; height: 28px;">
                <Icons name="hard-drive" :size="15" />
              </div>
              <div>
                <div style="font-size: 12px; font-weight: 600; color: var(--on-surface);">Storage & Cache</div>
                <div style="font-size: 11px; color: var(--on-surface-variant);">
                  {{ storageStats.media_count }} file{{ storageStats.media_count === 1 ? '' : 's' }} ({{ storageStats.media_size }}) · {{ storageStats.free_size }} free
                </div>
              </div>
            </div>
            <div>
              <button
                v-if="storageStats.junk_count > 0"
                class="btn btn-secondary junk-clean-btn active"
                :disabled="isCleaningJunk"
                @click="cleanJunk"
                title="Clean leftover temporary files"
              >
                <Icons name="broom" :size="12" />
                <span>Clean {{ storageStats.junk_size }}</span>
              </button>
              <button
                v-else
                class="btn btn-secondary junk-clean-btn"
                :disabled="isCleaningJunk"
                @click="fetchStorageStats"
                title="Refresh storage"
              >
                <Icons name="refresh" :size="12" />
                <span>Optimal</span>
              </button>
            </div>
          </div>

          <div class="storage-bar-track" v-if="storageBarPercent > 0">
            <div class="storage-bar-fill media" :style="{ width: storageBarPercent + '%' }"></div>
          </div>
        </div>
      </div>

      <div class="tab-pane">
        
                <section class="md3-card" style="margin-top: 4px;">
          <div style="display: flex; align-items: center; justify-content: space-between; margin-bottom: 12px;">
            <div style="display: flex; align-items: center; gap: 8px;">
              <div class="icon-badge" :class="cookiesActive ? '' : 'secondary'">
                <Icons name="settings" :size="16" />
              </div>
              <div>
                <div style="font-size: 13px; font-weight: 600; color: var(--on-surface);">Platform cookies</div>
                <div style="font-size: 11px; color: var(--on-surface-variant);">
                  {{ cookiesActive ? `${cookiesLines} lines configured` : 'Optional — only needed for private or login-walled content' }}
                </div>
              </div>
            </div>
            <div style="display: flex; align-items: center; gap: 6px;">
              <span class="badge-pill" :class="{ active: cookiesActive }">
                {{ cookiesActive ? 'Active' : 'Not set' }}
              </span>
              <button
                v-if="cookiesText.trim()"
                class="btn btn-secondary"
                style="padding: 3px 8px; font-size: 11px; gap: 4px; height: 24px;"
                @click="isCookiesBlurred = !isCookiesBlurred"
                :title="isCookiesBlurred ? 'Show cookies' : 'Hide cookies'"
              >
                <Icons :name="isCookiesBlurred ? 'eye' : 'eye-off'" :size="12" />
                <span>{{ isCookiesBlurred ? 'Show' : 'Hide' }}</span>
              </button>
            </div>
          </div>

          <div style="margin-top: 10px;">
            <textarea
              class="cookies-textarea"
              :style="isCookiesBlurred && cookiesText.trim() ? 'filter: blur(5px); user-select: none;' : ''"
              v-model="cookiesText"
              placeholder="# Paste Netscape cookies.txt or standard header string here&#10;.tiktok.com&#9;TRUE&#9;/&#9;TRUE&#9;0&#9;sessionid&#9;...&#10;.instagram.com&#9;TRUE&#9;/&#9;TRUE&#9;0&#9;sessionid&#9;..."
            ></textarea>
          </div>

                    <div style="display: flex; gap: 8px; margin-top: 12px;">
            <button class="btn btn-primary" style="flex: 1; padding: 10px;" @click="saveCookies" :disabled="!cookiesText.trim()">
              <Icons name="check" :size="14" />
              Save cookies
            </button>
            <button class="btn btn-secondary" style="padding: 10px 14px;" @click="pasteCookiesClipboard">
              <Icons name="clipboard" :size="14" />
              Paste
            </button>
            <button
              v-if="cookiesActive"
              class="btn btn-secondary soft-fade-in"
              style="padding: 10px 14px; color: var(--error);"
              @click="clearCookies"
            >
              <Icons name="trash" :size="14" />
              Clear
            </button>
          </div>
        </section>

        <div class="section-title">Account sessions</div>
        <div class="md3-card" style="padding: 12px;">
          <div class="cookie-health-grid">
            <div
              v-for="acc in cookieAccounts"
              :key="acc.id"
              class="cookie-health-item"
              :class="{ active: acc.active }"
            >
              <div class="cookie-health-icon">
                <Icons :name="acc.icon" :size="15" />
              </div>
              <div class="cookie-health-info">
                <div class="cookie-health-name">{{ acc.name }}</div>
                <div class="cookie-health-desc">{{ acc.detail }}</div>
              </div>
              <span class="cookie-status-dot" :class="{ active: acc.active }" :title="acc.active ? 'Active' : 'Not configured'"></span>
            </div>
          </div>
        </div>

        <div class="section-title">Cookie guide</div>
        
        <div class="md3-card">
          <div style="font-size: 13px; font-weight: 600; color: var(--on-surface); margin-bottom: 6px;">
            Why configure cookies?
          </div>
          <div style="font-size: 12px; color: var(--on-surface-variant); line-height: 1.6;">
            Platforms often restrict or rate-limit anonymous requests. Adding your browser cookies allows HyperDL to authenticate queries as your account session, enabling:
          </div>
          <ul style="margin: 8px 0 0 16px; font-size: 12px; color: var(--on-surface-variant); line-height: 1.6;">
            <li>Full 1080p and original stream bitrates without watermarks</li>
            <li>Private reels, friend-only TikToks, and restricted posts</li>
            <li>Higher rate limits and automated challenge bypassing</li>
          </ul>
        </div>

        <div class="md3-card">
          <div style="font-size: 13px; font-weight: 600; color: var(--on-surface); margin-bottom: 8px;">
            How to export cookies
          </div>
          <div class="guide-steps">
            <div class="guide-step">
              <div class="step-num">1</div>
              <div class="step-desc">
                Install a browser extension such as <b>Get cookies.txt Locally</b> on Kiwi Browser, Firefox Android, or desktop Chrome.
              </div>
            </div>
            <div class="guide-step">
              <div class="step-num">2</div>
              <div class="step-desc">
                Sign in to TikTok, Instagram, or X in that browser.
              </div>
            </div>
            <div class="guide-step">
              <div class="step-num">3</div>
              <div class="step-desc">
                Open the extension, export your cookies, and copy the text.
              </div>
            </div>
            <div class="guide-step">
              <div class="step-num">4</div>
              <div class="step-desc">
                Paste the text into the box above and tap <b>Save cookies</b>. The file is saved at <code style="font-size: 11px; background: var(--surface-container-high); padding: 1px 4px; border-radius: 4px;">/data/adb/hyperdl/cookies.txt</code> with secure root permissions (0600).
              </div>
            </div>
          </div>
        </div>

      </div>

      <div class="tab-pane">
        
                <section class="md3-card" style="margin-top: 4px;">
          <div style="font-size: 13px; font-weight: 600; color: var(--on-surface); margin-bottom: 12px;">
            System environment
          </div>

          <div style="display: flex; flex-direction: column; gap: 8px; font-size: 12px;">
            <div style="display: flex; justify-content: space-between; border-bottom: 1px solid var(--surface-container-high); padding-bottom: 6px;">
              <span style="color: var(--on-surface-variant);">Python runtime</span>
              <span style="font-family: inherit; font-variant-numeric: tabular-nums; color: var(--on-surface);">{{ sysInfo.python || 'Auto-detecting...' }}</span>
            </div>
            <div style="display: flex; justify-content: space-between; border-bottom: 1px solid var(--surface-container-high); padding-bottom: 6px;">
              <span style="color: var(--on-surface-variant);">Audio encoder</span>
              <span style="font-family: inherit; color: var(--on-surface);">{{ sysInfo.has_ffmpeg ? 'FFmpeg (Universal)' : 'Direct Stream' }}</span>
            </div>
            <div style="display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid var(--surface-container-high); padding-bottom: 6px;">
              <span style="color: var(--on-surface-variant);">Audio format</span>
              <div style="display: flex; align-items: center; gap: 6px;">
                <button
                  class="btn"
                  :class="audioFormat === 'mp3' ? 'btn-primary' : 'btn-secondary'"
                  style="padding: 2px 8px; font-size: 10px; height: 22px; border-radius: 6px; font-weight: 600;"
                  @click="setAudioFormat('mp3')"
                >
                  MP3 320k
                </button>
                <button
                  class="btn"
                  :class="audioFormat === 'flac' ? 'btn-primary' : 'btn-secondary'"
                  style="padding: 2px 8px; font-size: 10px; height: 22px; border-radius: 6px; font-weight: 600;"
                  @click="setAudioFormat('flac')"
                >
                  FLAC HD
                </button>
                <button
                  class="btn"
                  :class="audioFormat === 'm4a' ? 'btn-primary' : 'btn-secondary'"
                  style="padding: 2px 8px; font-size: 10px; height: 22px; border-radius: 6px; font-weight: 600;"
                  @click="setAudioFormat('m4a')"
                >
                  M4A
                </button>
                <button
                  class="btn"
                  :class="audioFormat === 'opus' ? 'btn-primary' : 'btn-secondary'"
                  style="padding: 2px 8px; font-size: 10px; height: 22px; border-radius: 6px; font-weight: 600;"
                  @click="setAudioFormat('opus')"
                >
                  Opus
                </button>
              </div>
            </div>
            <div style="display: flex; justify-content: space-between; border-bottom: 1px solid var(--surface-container-high); padding-bottom: 6px;">
              <span style="color: var(--on-surface-variant);">Module version</span>
              <span style="font-family: inherit; font-variant-numeric: tabular-nums; color: var(--on-surface);">{{ sysInfo.version || 'v1.3.65' }}</span>
            </div>
            <div style="display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid var(--surface-container-high); padding-bottom: 6px;">
              <span style="color: var(--on-surface-variant);">HyperDL update</span>
              <div style="display: flex; align-items: center; gap: 8px; min-width: 0; flex: 1; justify-content: flex-end;">
                <span v-if="moduleUpdate.latest" style="font-family: inherit; font-variant-numeric: tabular-nums; color: var(--on-surface); font-size: 11px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">{{ moduleUpdate.has_update ? moduleUpdate.latest + ' available' : moduleUpdate.latest }}</span>
                <button
                  class="btn"
                  :class="moduleUpdate.has_update ? 'btn-primary' : 'btn-secondary'"
                  style="padding: 3px 8px; font-size: 10px; height: 22px; min-width: 86px; justify-content: center; border-radius: 6px; font-weight: 600; flex-shrink: 0;"
                  :disabled="moduleChecking"
                  @click="handleModuleUpdateAction"
                >
                  <span v-if="moduleChecking" class="spin-loader" style="width: 10px; height: 10px; margin-right: 4px;">
                    <Icons name="refresh" :size="10" />
                  </span>
                  <span :key="moduleChecking ? 'checking' : (moduleUpdate.latest ? (moduleUpdate.has_update ? 'view' : 'checked') : 'check')" class="swap-fade-in">{{ moduleChecking ? 'Checking...' : (moduleUpdate.latest ? (moduleUpdate.has_update ? 'View' : 'Checked') : 'Check update') }}</span>
                </button>
              </div>
            </div>
            <div v-if="moduleUpdate.has_update && moduleUpdate.notes" class="soft-fade-in" style="font-size: 11px; color: var(--on-surface-variant); padding: 6px 0; border-bottom: 1px solid var(--surface-container-high);">
              {{ moduleUpdate.notes }}
              <a href="https://github.com/itswill00/HyperDL/releases" target="_blank" rel="noopener noreferrer" style="color: var(--primary); text-decoration: underline; font-weight: 600;">Get it here</a>
            </div>
            <div style="display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid var(--surface-container-high); padding-bottom: 6px;">
              <span style="color: var(--on-surface-variant);">yt-dlp binary</span>
              <div style="display: flex; align-items: center; gap: 8px;">
                <span style="font-family: inherit; font-variant-numeric: tabular-nums; color: var(--on-surface);">{{ ytdlpInfo.current || '—' }}</span>
                <button
                  class="btn"
                  :class="ytdlpInfo.has_update ? 'btn-primary' : 'btn-secondary'"
                  style="padding: 3px 8px; font-size: 10px; height: 22px; min-width: 86px; justify-content: center; border-radius: 6px; font-weight: 600;"
                  :disabled="ytdlpChecking || ytdlpUpdating"
                  @click="handleYtdlpAction"
                >
                  <span v-if="ytdlpChecking || ytdlpUpdating" class="spin-loader" style="width: 10px; height: 10px; margin-right: 4px;">
                    <Icons name="refresh" :size="10" />
                  </span>
                  <span :key="ytdlpButtonLabel" class="swap-fade-in">{{ ytdlpButtonLabel }}</span>
                </button>
              </div>
            </div>
            <div style="display: flex; justify-content: space-between; border-bottom: 1px solid var(--surface-container-high); padding-bottom: 6px;">
              <span style="color: var(--on-surface-variant);">Available storage</span>
              <span style="font-family: inherit; font-variant-numeric: tabular-nums; color: var(--on-surface);">{{ sysInfo.storage_free || storageFree || '—' }}</span>
            </div>
            <div style="display: flex; justify-content: space-between; border-bottom: 1px solid var(--surface-container-high); padding-bottom: 6px;">
              <span style="color: var(--on-surface-variant);">Stored cookies</span>
              <span style="color: var(--on-surface);">{{ cookiesActive ? 'Active' : 'Not set' }}</span>
            </div>
            <div style="display: flex; justify-content: space-between;">
              <span style="color: var(--on-surface-variant);">Root bridge</span>
              <span style="color: var(--on-surface);">KernelSU / APatch / Magisk</span>
            </div>
          </div>
        </section>

        <div class="section-title">Community & Support</div>
        <div class="md3-list-group">
          <a class="md3-list-row clickable" href="https://t.me/noticesa" target="_blank" rel="noopener noreferrer" style="text-decoration: none;">
            <div style="display: flex; align-items: center; gap: 12px; min-width: 0; flex: 1;">
              <div class="icon-badge secondary">
                <Icons name="telegram" :size="18" />
              </div>
              <div>
                <div style="font-size: 13px; font-weight: 600; color: var(--on-surface);">Telegram</div>
                <div style="font-size: 11px; color: var(--on-surface-variant);">@noticesa · Updates & Discussion</div>
              </div>
            </div>
            <Icons name="chevron-right" :size="16" style="color: var(--on-surface-variant);" />
          </a>

          <a class="md3-list-row clickable" href="https://sociabuzz.com/noticesa/tribe" target="_blank" rel="noopener noreferrer" style="text-decoration: none;">
            <div style="display: flex; align-items: center; gap: 12px; min-width: 0; flex: 1;">
              <div class="icon-badge secondary">
                <Icons name="heart" :size="18" style="color: #ff6b81;" />
              </div>
              <div>
                <div style="font-size: 13px; font-weight: 600; color: var(--on-surface);">Support Development</div>
                <div style="font-size: 11px; color: var(--on-surface-variant);">Donate via SociaBuzz Tribe</div>
              </div>
            </div>
            <Icons name="chevron-right" :size="16" style="color: var(--on-surface-variant);" />
          </a>
        </div>

                <div style="display: flex; align-items: center; justify-content: space-between; margin-top: 18px; margin-bottom: 8px;">
          <div class="section-title" style="margin: 0;">Activity log</div>
          <div style="display: flex; gap: 6px; align-items: center;">
            <button class="btn btn-secondary" style="padding: 4px 8px; font-size: 11px; gap: 4px;" @click="fetchLogs" title="Refresh log">
              <Icons name="refresh" :size="12" />
              <span>Refresh</span>
            </button>
            <button class="btn btn-secondary" style="padding: 4px 8px; font-size: 11px; gap: 4px;" @click="copyLogs" title="Copy log">
              <Icons name="copy" :size="12" />
              <span>Copy</span>
            </button>
            <button class="btn btn-secondary" style="padding: 4px 8px; font-size: 11px; gap: 4px; color: var(--error);" @click="clearLogs" title="Clear log">
              <Icons name="trash" :size="12" />
              <span>Clear</span>
            </button>
          </div>
        </div>

        <div class="terminal-card" ref="terminalCard">
          <div class="log-filter-row">
            <div class="chips-row" style="margin: 0;">
              <div class="chip-item" :class="{ active: logFilter === 'all' }" @click="logFilter = 'all'">
                <span>All</span>
              </div>
              <div class="chip-item" :class="{ active: logFilter === 'errors' }" @click="logFilter = 'errors'">
                <span>Errors</span>
              </div>
              <div class="chip-item" :class="{ active: logFilter === 'warnings' }" @click="logFilter = 'warnings'">
                <span>Warnings</span>
              </div>
              <div class="chip-item" :class="{ active: logFilter === 'info' }" @click="logFilter = 'info'">
                <span>Info</span>
              </div>
            </div>
            <label class="log-autoscroll">
              <input type="checkbox" v-model="logAutoScroll" />
              <span>Follow</span>
            </label>
          </div>
          <div v-if="filteredLogRows.length === 0" class="log-empty soft-fade-in">No matching entries. Try another filter or refresh.</div>
          <div v-else class="log-rows">
            <div v-for="row in filteredLogRows" :key="row.id" class="log-row" :class="'log-' + row.level">
              <span class="log-dot"></span>
              <span class="log-text">{{ row.text }}</span>
            </div>
          </div>
        </div>

      </div>

      <div v-if="isVaultActive" class="tab-pane">
        <section class="md3-card" style="margin-top: 4px; margin-bottom: 12px;">
          <div style="display: flex; align-items: center; justify-content: space-between;">
            <div style="display: flex; align-items: center; gap: 8px;">
              <div class="icon-badge secondary">
                <Icons name="lock" :size="16" />
              </div>
              <div>
                <div style="font-size: 13px; font-weight: 600; color: var(--on-surface);">Private Vault ({{ vaultList.length }})</div>
                <div style="font-size: 11px; color: var(--on-surface-variant);">Hidden from gallery · {{ vaultTotalBytes > 0 ? formatFileSize(vaultTotalBytes) : '0 B' }} · not encryption</div>
              </div>
            </div>
            <div style="display: flex; gap: 6px; align-items: center;">
              <button
                class="btn btn-secondary"
                style="padding: 4px 8px; font-size: 11px; display: flex; align-items: center; gap: 4px;"
                @click="isVaultBlurred = !isVaultBlurred"
              >
                <Icons :name="isVaultBlurred ? 'eye' : 'eye-off'" :size="12" />
                <span>{{ isVaultBlurred ? 'Unblur' : 'Blur' }}</span>
              </button>
              <button
                class="btn btn-secondary"
                style="padding: 4px 8px; font-size: 11px; display: flex; align-items: center; gap: 4px;"
                @click="fetchVaultHistory"
                title="Refresh vault"
              >
                <Icons name="refresh" :size="12" />
              </button>
            </div>
          </div>
        </section>

        <div class="md3-list-group" v-if="vaultList.length > 0">
          <div
            v-for="item in vaultList"
            :key="item.path"
            class="md3-list-row stagger-in"
            style="display: flex; align-items: center; gap: 8px;"
          >
            <div style="display: flex; align-items: center; gap: 10px; min-width: 0; flex: 1; cursor: pointer;" @click="openMedia(item.path)">
              <div class="icon-badge secondary">
                <Icons :name="getExtIcon(item.ext)" :size="15" />
              </div>
              <div style="min-width: 0; flex: 1;">
                <div
                  style="font-size: 12px; font-weight: 600; color: var(--on-surface); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; transition: filter 0.45s ease;"
                  :style="isVaultBlurred ? 'filter: blur(5px); user-select: none;' : ''"
                >
                  {{ item.name }}
                </div>
                <div style="font-size: 10px; color: var(--on-surface-variant); font-family: inherit; font-variant-numeric: tabular-nums; margin-top: 1px; line-height: 1.3; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">
                  <span style="color: var(--primary); font-weight: 500;">Vault/Stream · </span>{{ item.size }} · {{ (item.ext || '').toLowerCase() }}
                </div>
              </div>
            </div>

            <div style="display: flex; align-items: center; gap: 6px;">
              <button class="btn btn-icon" :disabled="openingPath === item.path" @click.stop="openMedia(item.path)" title="Play">
                <Icons name="play" :size="14" />
              </button>
              <button class="btn btn-icon" style="color: var(--error);" @click.stop="deleteVaultItem(item)" title="Delete">
                <Icons name="trash" :size="14" />
              </button>
            </div>
          </div>
        </div>

        <div v-else class="md3-card soft-fade-in" style="text-align: center; padding: 28px 16px; opacity: 0.7;">
          <Icons name="lock" :size="28" style="color: var(--on-surface-variant); margin-bottom: 8px;" />
          <div style="font-size: 12px; font-weight: 600; color: var(--on-surface);">Vault is empty</div>
          <div style="font-size: 11px; color: var(--on-surface-variant); margin-top: 4px;">
            Matched links land here, hidden from gallery apps.
          </div>
        </div>

        <section class="md3-card" style="margin-top: 12px;">
          <div style="display: flex; align-items: center; justify-content: space-between; margin-bottom: 6px;">
            <div>
              <div style="font-size: 13px; font-weight: 600; color: var(--on-surface);">Watched domains ({{ vaultDomainsCount }})</div>
              <div style="font-size: 11px; color: var(--on-surface-variant);">Links from these sites go to the vault. One per line.</div>
            </div>
            <button class="btn btn-secondary" style="padding: 3px 8px; font-size: 11px; height: 24px;" @click="loadVaultDomains" title="Reload list">
              <Icons name="refresh" :size="12" />
            </button>
          </div>
          <textarea
            v-model="vaultDomainsText"
            class="cookies-textarea"
            style="min-height: 110px;"
            placeholder="example.com"
            spellcheck="false"
          ></textarea>
          <div style="display: flex; gap: 8px; margin-top: 8px;">
            <button class="btn btn-primary" style="flex: 1; height: 36px; font-size: 12px;" @click="saveVaultDomains">
              Save list
            </button>
          </div>
        </section>
      </div>

      <div style="display: flex; flex-direction: column; align-items: center; gap: 8px; padding: 28px 0 16px 0;">
        <div style="display: flex; align-items: center; gap: 12px; font-size: 11px;">
          <a href="https://t.me/noticesa" target="_blank" rel="noopener noreferrer" style="color: var(--on-surface-variant); text-decoration: none; display: flex; align-items: center; gap: 5px;">
            <Icons name="telegram" :size="13" />
            <span>@noticesa</span>
          </a>
          <span style="color: var(--outline-variant);">·</span>
          <a href="https://sociabuzz.com/noticesa/tribe" target="_blank" rel="noopener noreferrer" style="color: var(--primary); text-decoration: none; display: flex; align-items: center; gap: 5px; font-weight: 500;">
            <Icons name="heart" :size="13" style="color: #ff6b81;" />
            <span>Donate</span>
          </a>
        </div>
        <div style="font-size: 11px; opacity: 0.5;">
          HyperDL · Maintained by @noticesa
        </div>
      </div>

    </main>

    <transition name="toast-fade">
      <div v-if="toast.show" class="toast-pill" :class="toast.type">
        <Icons
          :name="toast.type === 'error' ? 'close' : (toast.type === 'success' ? 'check' : (toast.type === 'warning' ? 'alert-triangle' : 'info'))"
          :size="14"
          :style="toast.type === 'error' ? 'color: var(--error);' : (toast.type === 'success' ? 'color: var(--success);' : (toast.type === 'warning' ? 'color: #ffb74d;' : 'color: var(--primary);'))"
        />
        <span>{{ toast.message }}</span>
      </div>
    </transition>

    <div v-if="showResolutionPicker" class="sheet-overlay" :class="{ closing: sheetClosing }" @click.self="closeResolutionPicker">
      <div class="sheet-panel">
        <div style="display: flex; align-items: center; justify-content: space-between; margin-bottom: 12px;">
          <div style="display: flex; align-items: center; gap: 8px;">
            <span style="font-size: 14px; font-weight: 600; color: var(--on-surface);">Select Resolution</span>
            <span class="badge-pill" style="font-size: 10px; padding: 2px 7px;">YouTube</span>
          </div>
          <button class="icon-btn" type="button" @click.stop="closeResolutionPicker">
            <Icons name="close" :size="18" />
          </button>
        </div>

        <div v-if="isProbingResolutions" class="rise-in" style="display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 28px 16px; gap: 10px;">
          <div class="spin-loader" style="width: 26px; height: 26px; color: var(--primary);">
            <Icons name="refresh" :size="24" />
          </div>
          <div style="font-size: 13px; font-weight: 500; color: var(--on-surface);">Detecting video resolutions...</div>
          <div style="font-size: 11px; color: var(--on-surface-variant);">Checking available streams & sizes</div>
        </div>

        <div v-else class="resolution-list soft-fade-in">
          <div v-if="probeThumb" class="soft-fade-in" style="margin-bottom: 8px; border-radius: 10px; overflow: hidden;">
            <img :src="probeThumb" alt="" referrerpolicy="no-referrer" style="width: 100%; display: block; aspect-ratio: 16/9; object-fit: cover;" loading="lazy" />
          </div>
          <button
            v-for="r in resolutions"
            :key="r.height || r.format_id"
            type="button"
            class="resolution-row stagger-in"
            @click.stop="downloadWithResolution(r)"
          >
            <span class="res-label">
              <span class="res-badge">{{ r.badge || (r.height >= 720 ? (r.height >= 2160 ? '4K' : (r.height >= 1440 ? '2K' : 'HD')) : 'SD') }}</span>
              <span>{{ r.label || (r.height + 'p') }}</span>
              <span v-if="r.fps && r.fps > 30" class="fps-tag">{{ Math.round(r.fps) }}fps</span>
            </span>
            <span class="res-size">{{ formatFileSize(r.filesize) || r.desc || 'Preset' }}</span>
          </button>
        </div>

        <div style="display: flex; gap: 8px; margin-top: 12px;">
          <button class="btn btn-secondary" type="button" style="flex: 1; height: 38px; font-size: 12px;" @click.stop="downloadWithResolution(null)">
            {{ isProbingResolutions ? 'Download Best Quality' : 'Best Available Quality' }}
          </button>
          <button class="btn btn-secondary" type="button" style="flex: 1; height: 38px; font-size: 12px; color: var(--error); border-color: rgba(255, 107, 107, 0.3);" @click.stop="closeResolutionPicker">
            Cancel
          </button>
        </div>
      </div>
    </div>

    <div v-if="confirmDialog.show" class="dialog-backdrop" :class="{ closing: dialogClosing }" @click.self="resolveConfirm(false)">
      <div class="dialog-card">
        <div class="dialog-title">{{ confirmDialog.title }}</div>
        <div class="dialog-message">{{ confirmDialog.message }}</div>
        <div class="dialog-actions">
          <button class="btn btn-secondary dialog-btn" type="button" @click.stop="resolveConfirm(false)">
            Cancel
          </button>
          <button
            class="btn dialog-btn"
            type="button"
            :style="confirmDialog.isDestructive ? 'background: var(--error); color: #fff; border-color: var(--error);' : 'background: var(--primary); color: var(--on-primary);'"
            @click.stop="resolveConfirm(true)"
          >
            {{ confirmDialog.confirmText }}
          </button>
        </div>
      </div>
    </div>



    <div v-if="previewModal.show" class="preview-backdrop" :class="{ closing: previewClosing }" @click.self="closePreview">
      <div class="preview-card">
        <div class="preview-top-bar">
          <div class="preview-title-box">
            <div class="preview-filename">{{ cleanDisplayName(previewModal.item?.name) }}</div>
            <div class="preview-meta">
              {{ previewModal.item?.size }} · {{ (previewModal.item?.ext || '').toLowerCase() }}
              <span v-if="previewImagesList.length > 1 && previewModal.isImage">
                · {{ currentImageIndex + 1 }} of {{ previewImagesList.length }}
              </span>
            </div>
          </div>
          <button class="btn btn-icon preview-close-btn" @click="closePreview" title="Close">
            <Icons name="close" :size="16" />
          </button>
        </div>

        <div class="preview-body" @touchstart="onPreviewTouchStart" @touchend="onPreviewTouchEnd">
          <div v-if="previewLoading && !previewData" class="preview-center-box soft-fade-in">
            <div class="spinner"></div>
            <div style="font-size: 12px; color: var(--on-surface-variant); margin-top: 10px;">Loading preview...</div>
          </div>

          <div v-else-if="previewModal.isImage && previewData" class="preview-image-container soft-fade-in">
            <img :key="String(currentImageIndex)" :src="previewData" class="preview-image soft-fade-in" :alt="previewModal.item?.name" />
            <div v-if="previewNavLoading" style="position: absolute; top: 8px; right: 8px; padding: 4px 10px; font-size: 10px; color: var(--on-surface-variant); background: rgba(0,0,0,0.6); border-radius: 999px;">Loading...</div>
            
            <button
              v-if="previewImagesList.length > 1"
              class="preview-nav-btn prev"
              :disabled="currentImageIndex <= 0 || previewNavLoading"
              @click="navigatePreview(-1)"
              title="Previous"
            >
              <Icons name="chevron-left" :size="20" />
            </button>
            <button
              v-if="previewImagesList.length > 1"
              class="preview-nav-btn next"
              :disabled="currentImageIndex >= previewImagesList.length - 1 || previewNavLoading"
              @click="navigatePreview(1)"
              title="Next"
            >
              <Icons name="chevron-right" :size="20" />
            </button>
          </div>

          <div v-else class="preview-center-box soft-fade-in">
            <div class="icon-badge secondary" style="width: 48px; height: 48px; margin-bottom: 12px;">
              <Icons name="image" :size="24" />
            </div>
            <div style="font-size: 13px; font-weight: 600; color: var(--on-surface);">
              {{ previewError || 'Preview not available' }}
            </div>
            <div style="font-size: 11px; color: var(--on-surface-variant); margin-top: 4px;">
              Tap 'Open in app' to view in gallery
            </div>
          </div>
        </div>

        <div class="preview-bottom-bar">
          <button class="btn btn-secondary" style="padding: 8px 14px; font-size: 12px; gap: 6px;" @click="openMedia(previewModal.item?.path)">
            <Icons name="external-link" :size="14" />
            <span>Open in app</span>
          </button>
          <button class="btn btn-secondary" style="padding: 8px 14px; font-size: 12px; color: var(--error); gap: 6px;" @click="deleteFromPreview">
            <Icons name="trash" :size="14" />
            <span>Delete</span>
          </button>
        </div>
      </div>
    </div>

  </div>
</template>

<script setup>
import { ref, computed, nextTick, onMounted, onUnmounted } from 'vue'
import { execCommand, openMediaFile, openFolder, base64EncodeUtf8, base64DecodeUtf8 } from '@/helpers/shell.js'
import {
  isNetworkError as pureIsNetworkError,
  formatErrorMessage,
  formatProgressInfo,
  formatSpeedInfo,
  formatFileSize,
  formatTruncatedUrl,
  cleanDisplayName,
  platformOfFolder,
  isVideoExt,
  isImageExt,
  isAudioExt,
  getExtIcon,
  needsResolutionPicker,
  shellEscape,
  extractUrl,
  extractUrls,
  STANDARD_RESOLUTIONS,
} from '@/helpers/format.js'
import Icons from '@/components/Icons.vue'

function readStoredValue(key, fallback) {
  try {
    return localStorage.getItem(key) || fallback
  } catch (e) {
    // Some WebViews throw when storage is disabled; a failed read must not
    // stop the whole app from mounting.
    return fallback
  }
}

const activeTab = ref('download')
const contentArea = ref(null)
const url = ref('')
const urlInput = ref(null)
const terminalCard = ref(null)
const selectedFormat = ref('video')
const audioFormat = ref(readStoredValue('hyperdl_audio_fmt', 'mp3'))
const isProcessing = ref(false)
const autoDl = ref(false)
const storageFree = ref('')
const toast = ref({ show: false, message: '', type: 'info' })
const isOnline = ref(typeof navigator !== 'undefined' && 'onLine' in navigator ? navigator.onLine : true)

async function setAudioFormat(fmt) {
  audioFormat.value = fmt
  try {
    localStorage.setItem('hyperdl_audio_fmt', fmt)
  } catch (e) {}
  try {
    await runBridge('set_audio_format', fmt)
    showToast(`Audio format set to ${fmt.toUpperCase()}`, 'success')
  } catch (e) {}
}

const resolutions = ref([])
const showResolutionPicker = ref(false)
const isProbingResolutions = ref(false)
const pendingUrl = ref('')
const probeThumb = ref('')
const probeSubs = ref([])
const subLangs = ref('none')
const playlistMode = ref(false)
const plStart = ref('')
const plEnd = ref('')

function loadQueue() {
  try {
    const raw = localStorage.getItem('hyperdl_queue')
    const arr = raw ? JSON.parse(raw) : []
    return Array.isArray(arr) ? arr.filter(i => i && i.url) : []
  } catch (e) { return [] }
}
const queue = ref(loadQueue())
function persistQueue() {
  try { localStorage.setItem('hyperdl_queue', JSON.stringify(queue.value.slice(0, 50))) } catch (e) {}
}

function loadFailed() {
  try {
    const raw = localStorage.getItem('hyperdl_failed')
    const arr = raw ? JSON.parse(raw) : []
    return Array.isArray(arr) ? arr.filter(i => i && i.url).slice(0, 20) : []
  } catch (e) { return [] }
}
const failedAttempts = ref(loadFailed())
function persistFailed() {
  try { localStorage.setItem('hyperdl_failed', JSON.stringify(failedAttempts.value.slice(0, 20))) } catch (e) {}
}

function recordFailed(url, fmt, error, extra) {
  if (!url) return
  failedAttempts.value = [
    { url, fmt: fmt || 'video', error: String(error || 'Download failed').slice(0, 160), time: Date.now(), extra: extra || null },
    ...failedAttempts.value.filter(i => i.url !== url)
  ].slice(0, 20)
  persistFailed()
}

function retryFailed(item) {
  failedAttempts.value = failedAttempts.value.filter(i => i.url !== item.url)
  persistFailed()
  url.value = item.url
  selectedFormat.value = item.fmt || 'video'
  doDownload(item.url, item.fmt || 'video', item.extra || null)
}

function dismissFailed(targetUrl) {
  failedAttempts.value = failedAttempts.value.filter(i => i.url !== targetUrl)
  persistFailed()
}

function enqueueCurrent() {
  const clean = extractUrl(url.value)
  if (!clean) {
    showToast('Paste a link first', 'warning')
    return
  }
  url.value = clean
  if (queue.value.some(i => i.url === clean && i.fmt === selectedFormat.value)) {
    showToast('Already in queue', 'info')
    return
  }
  queue.value.push({ url: clean, fmt: selectedFormat.value, time: Date.now() })
  persistQueue()
  showToast(`Queued (${queue.value.length})`, 'success')
}

function removeQueued(targetUrl) {
  queue.value = queue.value.filter(i => i.url !== targetUrl)
  persistQueue()
}

function clearQueue() {
  queue.value = []
  persistQueue()
}

function processQueue() {
  if (isProcessing.value || queue.value.length === 0) return
  if (task.value.status !== 'idle' && task.value.status !== 'completed' && task.value.status !== 'error') return
  const next = queue.value.shift()
  persistQueue()
  if (!next) return
  url.value = next.url
  selectedFormat.value = next.fmt || 'video'
  showToast(`Starting queued item (${queue.value.length} left)`, 'info')
  doDownload(next.url, next.fmt || 'video', null)
}
const cookiesText = ref('')
const cookiesActive = ref(false)
const cookiesLines = ref(0)
const isCookiesBlurred = ref(true)

const detectedClipUrl = ref('')
const lastDismissedClipUrl = ref('')

const storageStats = ref({
  media_count: 0,
  media_bytes: 0,
  media_size: '0 B',
  junk_count: 0,
  junk_bytes: 0,
  junk_size: '0 B',
  free_bytes: 0,
  free_size: '',
  total_bytes: 0,
  total_size: ''
})
const isCleaningJunk = ref(false)

const searchQuery = ref('')
const selectedCategory = ref('all')
const selectedPlatform = ref('')

const previewModal = ref({
  show: false,
  item: null,
  isImage: false,
  isMedia: false,
  isVideo: false,
  isAudio: false
})
const previewData = ref('')
const previewLoading = ref(false)
const previewError = ref('')
const previewNavLoading = ref(false)
const previewCache = ref(new Map())

const sysInfo = ref({ python: '', storage_free: '' })
const ytdlpInfo = ref({ current: '', latest: '', has_update: false })
const ytdlpChecking = ref(false)
const ytdlpUpdating = ref(false)

const ytdlpButtonLabel = computed(() => {
  if (ytdlpChecking.value) return 'Checking...'
  if (ytdlpUpdating.value) return 'Updating...'
  if (ytdlpInfo.value.has_update) return `Update to ${ytdlpInfo.value.latest}`
  if (ytdlpInfo.value.latest) return 'Up to date'
  return 'Check update'
})

async function handleYtdlpAction() {
  if (ytdlpInfo.value.has_update) {
    ytdlpUpdating.value = true
    try {
      const raw = await runBridge('update_ytdlp')
      if (raw && raw.startsWith('{')) {
        const res = JSON.parse(raw)
        if (res.success) {
          ytdlpInfo.value.current = res.version
          ytdlpInfo.value.latest = res.version
          ytdlpInfo.value.has_update = false
          showToast(`yt-dlp updated to ${res.version}`)
        } else {
          showToast(res.error || 'Update failed', 'error')
        }
      } else {
        showToast('Update failed: invalid response', 'error')
      }
    } catch (e) {
      showToast('Update failed: ' + String(e), 'error')
    } finally {
      ytdlpUpdating.value = false
    }
  } else {
    ytdlpChecking.value = true
    try {
      const raw = await runBridge('check_ytdlp')
      if (raw && raw.startsWith('{')) {
        const res = JSON.parse(raw)
        if (res.current) {
          ytdlpInfo.value = res
          if (res.has_update) {
            showToast(`yt-dlp update available: ${res.latest}`)
          } else {
            showToast(`yt-dlp is up to date (${res.current})`)
          }
        } else if (res.error) {
          showToast(res.error, 'error')
        }
      } else {
        showToast('Check failed: invalid response', 'error')
      }
    } catch (e) {
      showToast('Failed to check yt-dlp update', 'error')
    } finally {
      ytdlpChecking.value = false
    }
  }
}


const moduleUpdate = ref({ latest: '', notes: '', zip_url: '', has_update: false })
const moduleChecking = ref(false)

async function handleModuleUpdateAction() {
  moduleChecking.value = true
  try {
    const raw = await runBridge('check_update')
    if (raw && raw.startsWith('{')) {
      const res = JSON.parse(raw)
      if (res.latest_version) {
        moduleUpdate.value = {
          latest: res.latest_version,
          notes: res.notes || '',
          zip_url: res.zip_url || '',
          has_update: !!res.has_update
        }
        showToast(res.has_update ? `HyperDL update available: ${res.latest_version}` : `HyperDL is up to date (${res.latest_version})`)
      } else if (res.error) {
        showToast(res.error, 'error')
      }
    } else {
      showToast('Check failed: invalid response', 'error')
    }
  } catch (e) {
    showToast('Failed to check HyperDL update', 'error')
  } finally {
    moduleChecking.value = false
  }
}

const notifyMode = ref('normal')

async function loadNotifyMode() {
  try {
    const raw = await runBridge('get_notify_mode')
    const res = parseBridgeJson(raw)
    if (res && res.notify_mode) notifyMode.value = res.notify_mode
  } catch (e) {}
}

async function setNotifyMode(mode) {
  try {
    const raw = await runBridge('notify_mode', mode)
    const res = parseBridgeJson(raw)
    if (res && res.success === false) {
      showToast('Failed to update notification mode', 'error')
      return
    }
    notifyMode.value = mode
    showToast(mode === 'silent' ? 'Notifications silenced' : (mode === 'verbose' ? 'Verbose progress on' : 'Normal notifications'), 'success')
  } catch (e) {
    showToast('Failed to update notification mode', 'error')
  }
}

async function previewNotification() {
  try {
    const raw = await runBridge('notify_test')
    const res = parseBridgeJson(raw)
    if (res && res.success === false) {
      showToast('Failed to send notification', 'error')
      return
    }
    showToast('Sample notification sent', 'success')
  } catch (e) {
    showToast('Failed to send notification', 'error')
  }
}

const vaultDomainsText = ref('')
const vaultDomainsCount = ref(0)

async function loadVaultDomains() {
  try {
    const raw = await runBridge('get_vault_domains')
    const res = parseBridgeJson(raw)
    if (res) {
      const list = Array.isArray(res.domains) ? res.domains : []
      vaultDomainsText.value = list.join('\n')
      vaultDomainsCount.value = list.length
    }
  } catch (e) {}
}

async function saveVaultDomains() {
  try {
    const b64 = base64EncodeUtf8(vaultDomainsText.value)
    const raw = await runBridge('save_vault_domains', b64)
    const res = parseBridgeJson(raw)
    if (!res) {
      showToast('Failed to save vault list: no response from HyperDL', 'error')
      return
    }
    if (res.success) {
      vaultDomainsCount.value = res.domains
      showToast(`Vault list saved (${res.domains} domains)`, 'success')
    } else {
      showToast(res.error === 'no_valid_domains' ? 'No valid domains found' : 'Save failed', 'error')
    }
  } catch (e) {
    showToast('Failed to save vault list', 'error')
  }
}

const logContent = ref('Loading console log...')
const logFilter = ref('all')
const logAutoScroll = ref(true)
const sheetClosing = ref(false)
const dialogClosing = ref(false)
const previewClosing = ref(false)
let sheetCloseTimer = null
let dialogCloseTimer = null
let previewCloseTimer = null

function classifyLogLine(raw) {
  const line = (raw || '').trim()
  if (!line) return null
  try {
    const data = JSON.parse(line)
    if (data && typeof data.status === 'string') {
      const title = (data.title || '').trim()
      const pct = typeof data.percent === 'number' ? data.percent : null
      if (data.status === 'downloading' && pct !== null) {
        return { level: 'info', text: title ? `Downloading ${pct}% — ${title}` : `Downloading ${pct}%` }
      }
      if (data.status === 'resolving' || data.status === 'probing') {
        return { level: 'info', text: title ? `Working — ${title}` : 'Working...' }
      }
      if (data.status === 'completed') {
        return { level: 'success', text: title ? `Done — ${title}` : 'Download complete' }
      }
      if (data.status === 'error') {
        return { level: 'error', text: data.error ? `Failed — ${data.error}` : (title ? `Failed — ${title}` : 'Download failed') }
      }
      if (data.status === 'paused') {
        return { level: 'warnings', text: title ? `Paused — ${title}` : 'Download paused' }
      }
      return { level: 'info', text: title || data.status }
    }
  } catch (e) {}
  const low = line.toLowerCase()
  if (low.includes('traceback') || low.includes('exception') || low.includes('error') || low.includes('failed') || low.includes('denied') || low.includes('forbidden')) {
    return { level: 'error', text: line }
  }
  if (low.includes('warn') || low.includes('note:') || low.includes('retry') || low.includes('timeout') || low.includes('unavailable') || low.includes('expired')) {
    return { level: 'warnings', text: line }
  }
  if (low.includes('complete') || low.includes('success') || low.includes('saved') || low.includes('done')) {
    return { level: 'success', text: line }
  }
  return { level: 'info', text: line }
}

const filteredLogRows = computed(() => {
  const src = logContent.value || ''
  if (src === 'Loading console log...' || src === 'No log entries recorded yet.' || src === 'Failed to load console logs.') {
    return []
  }
  const rows = []
  const lines = src.split('\n')
  for (let i = 0; i < lines.length; i++) {
    const parsed = classifyLogLine(lines[i])
    if (!parsed) continue
    if (logFilter.value !== 'all' && parsed.level !== logFilter.value) {
      if (!(logFilter.value === 'info' && parsed.level === 'success')) continue
    }
    rows.push({ id: i, level: parsed.level, text: parsed.text })
    if (rows.length >= 200) break
  }
  return rows.slice(-120)
})

const confirmDialog = ref({
  show: false,
  title: 'Confirm',
  message: '',
  confirmText: 'Confirm',
  isDestructive: true,
  resolve: null
})

function showConfirm({ title = 'Confirm', message = '', confirmText = 'Confirm', isDestructive = true }) {
  return new Promise((resolve) => {
    dialogClosing.value = false
    confirmDialog.value = {
      show: true,
      title,
      message,
      confirmText,
      isDestructive,
      resolve
    }
  })
}

function resolveConfirm(result) {
  const cb = confirmDialog.value.resolve
  confirmDialog.value.resolve = null
  if (!confirmDialog.value.show) {
    if (cb) cb(result)
    return
  }
  dialogClosing.value = true
  if (cb) cb(result)
  clearTimeout(dialogCloseTimer)
  dialogCloseTimer = setTimeout(() => {
    confirmDialog.value.show = false
    dialogClosing.value = false
  }, 260)
}

let toastTimer = null
let pollTimer = null
let isPollingActive = false

const task = ref({
  status: 'idle',
  percent: 0,
  speed: '',
  eta: '',
  downloaded: '',
  total: '',
  title: '',
  file_path: '',
  error: '',
  url: '',
  fmt: 'video',
  format_id: '',
  height: ''
})

function saveActiveTaskToStorage(t) {
  try {
    if (!t || t.status === 'idle' || t.status === 'completed') {
      localStorage.removeItem('hyperdl_active_task')
    } else {
      localStorage.setItem('hyperdl_active_task', JSON.stringify({
        status: t.status,
        percent: t.percent || 0,
        downloaded: t.downloaded || '',
        total: t.total || '',
        speed: t.speed || '',
        eta: t.eta || '',
        title: t.title || '',
        url: t.url || url.value,
        fmt: t.fmt || selectedFormat.value,
        format_id: t.format_id || '',
        height: t.height || '',
        error: t.error || ''
      }))
    }
  } catch (e) {}
}

function loadActiveTaskFromStorage() {
  try {
    const raw = localStorage.getItem('hyperdl_active_task')
    if (raw) {
      const parsed = JSON.parse(raw)
      if (parsed && parsed.status !== 'completed' && parsed.status !== 'idle') {
        return parsed
      }
    }
  } catch (e) {}
  return null
}

const historyList = ref([])
const isVaultActive = ref(false)
const isVaultBlurred = ref(true)
const vaultList = ref([])
const vaultTotalBytes = computed(() => vaultList.value.reduce((sum, item) => sum + (Number(item.bytes) || 0), 0))

const availableTabs = computed(() => {
  return isVaultActive.value
    ? ['download', 'cookies', 'console', 'vault']
    : ['download', 'cookies', 'console']
})

let isProgrammaticScroll = false
let scrollDebounceTimer = null

function switchTab(tab, smooth = true) {
  activeTab.value = tab
  if (tab === 'vault') {
    fetchVaultHistory()
  }
  const tabs = availableTabs.value
  const idx = tabs.indexOf(tab)
  if (idx !== -1 && contentArea.value) {
    isProgrammaticScroll = true
    contentArea.value.scrollTo({
      left: idx * contentArea.value.clientWidth,
      behavior: smooth ? 'smooth' : 'auto'
    })
    if (scrollDebounceTimer) clearTimeout(scrollDebounceTimer)
    scrollDebounceTimer = setTimeout(() => {
      isProgrammaticScroll = false
    }, 400)
  }
}

function onContentScroll() {
  if (isProgrammaticScroll) return
  if (!contentArea.value) return
  const scrollLeft = contentArea.value.scrollLeft
  const width = contentArea.value.clientWidth
  if (width === 0) return
  const idx = Math.round(scrollLeft / width)
  const tabs = availableTabs.value
  if (tabs[idx] && tabs[idx] !== activeTab.value) {
    activeTab.value = tabs[idx]
    if (tabs[idx] === 'vault') {
      fetchVaultHistory()
    }
  }
}

function handleViewportResize() {
  if (!contentArea.value) return
  const tabs = availableTabs.value
  const idx = tabs.indexOf(activeTab.value)
  if (idx !== -1) {
    contentArea.value.scrollTo({
      left: idx * contentArea.value.clientWidth,
      behavior: 'auto'
    })
  }
}

let versionClickCount = 0
let versionClickTimer = null

async function setVaultEnabled(enabled, opts = {}) {
  try {
    const res = await runBridge('toggle_vault', enabled ? '1' : '0')
    const data = JSON.parse(res)
    const active = !!data.vault_enabled
    isVaultActive.value = active
    if (active) {
      showToast('Vault enabled', 'success')
      if (opts.goVault) {
        activeTab.value = 'vault'
        await fetchVaultHistory()
      }
      loadVaultDomains()
    } else {
      showToast('Vault disabled', 'info')
      if (activeTab.value === 'vault') {
        switchTab('download', false)
      }
    }
    return active
  } catch (e) {
    showToast('Vault toggle failed', 'error')
    return null
  }
}

async function toggleVaultFromSwitch(event) {
  const want = !!event.target.checked
  const active = await setVaultEnabled(want)
  if (active === null || active !== want) {
    event.target.checked = !want
  }
}

async function onVersionClick() {
  versionClickCount++
  if (versionClickTimer) clearTimeout(versionClickTimer)
  versionClickTimer = setTimeout(() => {
    versionClickCount = 0
  }, 2500)

  if (versionClickCount >= 5) {
    versionClickCount = 0
    await setVaultEnabled(!isVaultActive.value, { goVault: true })
  }
}

async function checkVaultStatus() {
  try {
    const raw = await runBridge('get_vault_status')
    if (raw) {
      const data = JSON.parse(raw)
      isVaultActive.value = !!data.vault_enabled
      if (isVaultActive.value && activeTab.value === 'vault') {
        fetchVaultHistory()
      }
    }
  } catch (e) {}
}

async function fetchVaultHistory() {
  try {
    const raw = await runBridge('list', 'vault')
    if (raw && raw.startsWith('[')) {
      const list = JSON.parse(raw)
      list.sort((a, b) => (b.mtime || 0) - (a.mtime || 0))
      vaultList.value = list
    }
  } catch (e) {}
}

async function deleteVaultItem(item) {
  const prevList = [...vaultList.value]
  vaultList.value = vaultList.value.filter(i => i.path !== item.path)
  try {
    const res = await runBridge('delete', item.path)
    const data = JSON.parse(res)
    if (!data.success) {
      vaultList.value = prevList
      showToast('Failed to delete: ' + (data.error || 'unknown'), 'error')
    } else {
      showToast('Vault file deleted', 'success')
    }
  } catch (e) {
    vaultList.value = prevList
    showToast('Failed to delete file', 'error')
  }
}

function showToast(message, type = 'info') {
  toast.value = { show: true, message, type }
  if (toastTimer) clearTimeout(toastTimer)
  toastTimer = setTimeout(() => {
    toast.value.show = false
  }, 2600)
}

const detectedPlatform = computed(() => {
  const u = url.value.toLowerCase()
  if (u.includes('tiktok.com') || u.includes('douyin.com')) return { name: 'TikTok', id: 'tiktok' }
  if (u.includes('instagram.com') || u.includes('instagr.am')) return { name: 'Instagram', id: 'instagram' }
  if (u.includes('twitter.com') || u.includes('x.com') || u.includes('t.co')) return { name: 'X', id: 'x' }
  if (u.includes('youtube.com') || u.includes('youtu.be')) return { name: 'YouTube', id: 'youtube' }
  if (u.includes('facebook.com') || u.includes('fb.watch') || u.includes('fb.com')) return { name: 'Facebook', id: 'facebook' }
  if (u.includes('reddit.com') || u.includes('redd.it')) return { name: 'Reddit', id: 'reddit' }
  if (u.includes('pinterest.com') || u.includes('pin.it')) return { name: 'Pinterest', id: 'pinterest' }
  if (u.includes('bsky.app')) return { name: 'Bluesky', id: 'bluesky' }
  if (u.includes('threads.net')) return { name: 'Threads', id: 'threads' }
  if (u.includes('bilibili.com') || u.includes('b23.tv')) return { name: 'Bilibili', id: 'bilibili' }
  if (u.includes('streamable.com')) return { name: 'Streamable', id: 'streamable' }
  return { name: 'Direct link', id: 'link' }
})

function isNetworkError(err) {
  if (!err) return false
  if (!isOnline.value) return true
  return pureIsNetworkError(err)
}

function handleOnline() {
  isOnline.value = true
  showToast('Internet connection restored', 'success')
  if (task.value.status === 'paused') {
    showToast('Network restored: Tap Resume to continue', 'info')
  }
}

function handleOffline() {
  isOnline.value = false
  showToast('Network connection unstable', 'warning')
}

function handleFocus() {
  checkClipboardSniffer()
  checkActiveTask()
}

function testConnectivity() {
  if (typeof navigator !== 'undefined' && navigator.onLine) {
    isOnline.value = true
    showToast('Network is online. Ready to download.', 'success')
  } else {
    isOnline.value = false
    showToast('Device is still offline. Please check your connection.', 'warning')
  }
}

const taskStatusTitle = computed(() => {
  switch (task.value.status) {
    case 'resolving': return 'Connecting...'
    case 'downloading': return 'Downloading...'
    case 'paused': return 'Download paused'
    case 'completed': return 'Download complete'
    case 'error': return isNetworkError(task.value.error) ? 'Network disconnected (Paused)' : 'Download failed'
    default: return 'Ready'
  }
})

function applyPastedLinks(urls) {
  if (!Array.isArray(urls) || urls.length === 0) return
  const first = urls[0]
  url.value = first
  prefetchProbe(first)
  let added = 0
  for (const u of urls.slice(1)) {
    if (queue.value.length >= 50) break
    if (queue.value.some(i => i.url === u && i.fmt === selectedFormat.value)) continue
    queue.value.push({ url: u, fmt: selectedFormat.value, time: Date.now() })
    added++
  }
  persistQueue()
  if (added > 0) {
    showToast(`First link ready — ${added} more queued`, 'success')
  } else if (urls.length > 1) {
    showToast('Extra links already in queue', 'info')
  }
}

function onPasteInput(e) {
  const text = (e && e.clipboardData && typeof e.clipboardData.getData === 'function')
    ? (e.clipboardData.getData('text') || '')
    : ''
  const urls = extractUrls(text)
  if (urls.length > 1) {
    if (e && typeof e.preventDefault === 'function') e.preventDefault()
    applyPastedLinks(urls)
    return
  }
  setTimeout(() => {
    if (url.value) {
      url.value = extractUrl(url.value)
      prefetchProbe(url.value)
    }
  }, 50)
}

function onUrlInput() {
  if (url.value && (url.value.includes('\n') || url.value.includes(' '))) {
    const clean = extractUrl(url.value)
    if (clean && clean !== url.value) {
      url.value = clean
    }
    prefetchProbe(url.value)
  }
}

function dismissTask() {
  saveActiveTaskToStorage(null)
  task.value = {
    status: 'idle',
    percent: 0,
    speed: '',
    downloaded: '',
    total: '',
    title: '',
    file_path: '',
    error: '',
    url: '',
    fmt: 'video',
    format_id: '',
    height: ''
  }
}

async function runBridge(action, ...args) {
  const safeAction = shellEscape(action)
  const safeParams = args.map(shellEscape).join(' ')
  const cmd = `if [ -x /data/adb/modules/hyperdl/bin/libhyperdl.so ]; then /data/adb/modules/hyperdl/bin/libhyperdl.so ${safeAction} ${safeParams}; elif [ -x /data/adb/modules/hyperdl/system/bin/libhyperdl.so ]; then /data/adb/modules/hyperdl/system/bin/libhyperdl.so ${safeAction} ${safeParams}; elif [ -x /data/adb/modules_update/hyperdl/bin/libhyperdl.so ]; then /data/adb/modules_update/hyperdl/bin/libhyperdl.so ${safeAction} ${safeParams}; elif [ -x /data/adb/modules_update/hyperdl/system/bin/libhyperdl.so ]; then /data/adb/modules_update/hyperdl/system/bin/libhyperdl.so ${safeAction} ${safeParams}; elif [ -x /system/bin/libhyperdl.so ]; then /system/bin/libhyperdl.so ${safeAction} ${safeParams}; else echo "binary_not_found"; fi`
  
  // Network updates and recursive cleanup can easily exceed the default
  // 15-second bridge budget. Keep the UI responsive for normal calls while
  // giving the long-running actions enough time to return their real result.
  const timeoutByAction = {
    check_update: 60000,
    check_ytdlp: 60000,
    update_ytdlp: 300000,
    clean_junk: 120000,
    probe_start: 50000,
    probe_result: 50000
  }
  const timeoutMs = timeoutByAction[action] || 15000
  const res = await execCommand(cmd, timeoutMs)
  return (res || '').trim()
}

// Bridge calls resolve with a JSON string (or an empty/notification string on
// failure) and never reject, so callers must inspect the payload instead of
// relying on try/catch. Returns null when the response is not usable JSON.
function parseBridgeJson(raw) {
  const text = String(raw || '').trim()
  if (!text || !text.startsWith('{')) return null
  try {
    const data = JSON.parse(text)
    return (data && typeof data === 'object') ? data : null
  } catch (e) {
    return null
  }
}

async function pasteClipboard() {
  if (urlInput.value) {
    urlInput.value.focus()
  }

  let text = ''
  if (typeof navigator !== 'undefined' && navigator.clipboard && navigator.clipboard.readText) {
    try {
      text = await navigator.clipboard.readText()
    } catch (e) {}
  }

  if (!text) {
    try {
      if (urlInput.value) {
        urlInput.value.focus()
        urlInput.value.select()
        await execCommand('input keyevent 279', 2000)
        await new Promise(resolve => setTimeout(resolve, 150))
        if (urlInput.value.value) {
          text = urlInput.value.value
        }
      }
    } catch (e) {}
  }

  if (!text) {
    try {
      const raw = await runBridge('get_clipboard')
      const parsed = parseBridgeJson(raw)
      if (parsed && parsed.clipboard_b64) {
        text = base64DecodeUtf8(parsed.clipboard_b64)
      }
    } catch (e) {}
  }

  if (text && text.trim()) {
    const urls = extractUrls(text)
    if (urls.length > 1) {
      applyPastedLinks(urls)
      return
    }
    url.value = extractUrl(text)
    showToast('Link pasted', 'success')
    prefetchProbe(url.value)
    return
  }

  if (urlInput.value) {
    urlInput.value.focus()
  }
  showToast('Tap & hold input box to paste', 'info')
}

let probePollTimer = null
const prefetchedUrl = ref('')
const prefetchTime = ref(0)

function prefetchProbe(u) {
  if (!u || showResolutionPicker.value) return
  let clean = ''
  try {
    clean = extractUrl(u)
  } catch (e) {
    return
  }
  if (!clean) return
  let isPickerHost = false
  try {
    isPickerHost = needsResolutionPicker(clean)
  } catch (e) {
    isPickerHost = false
  }
  // The resolution picker only applies to video requests; warming DNS is
  // harmless for any format, so it runs for every host.
  if (isPickerHost && selectedFormat.value !== 'video') return
  if (prefetchedUrl.value === clean && (Date.now() - prefetchTime.value) < 120000) return
  prefetchedUrl.value = clean
  prefetchTime.value = Date.now()
  if (isPickerHost) {
    runBridge('probe_start', clean).catch(() => {})
  } else {
    // Pre-resolve the host so the resolver's first connection is already warm.
    runBridge('warm', clean).catch(() => {})
  }
}

function stopProbing() {
  if (probePollTimer) {
    clearInterval(probePollTimer)
    probePollTimer = null
  }
}

function dismissSheet() {
  if (!showResolutionPicker.value || sheetClosing.value) return
  sheetClosing.value = true
  isProbingResolutions.value = false
  stopProbing()
  runBridge('cancel_probe').catch(() => {})
  clearTimeout(sheetCloseTimer)
  sheetCloseTimer = setTimeout(() => {
    showResolutionPicker.value = false
    sheetClosing.value = false
  }, 280)
}

function closeResolutionPicker() {
  dismissSheet()
}

async function startProbing(u) {
  stopProbing()
  isProbingResolutions.value = true
  resolutions.value = []

  const warm = prefetchedUrl.value === u && (Date.now() - prefetchTime.value) < 120000
  if (!warm) {
    prefetchedUrl.value = u
    prefetchTime.value = Date.now()
    try {
      await runBridge('probe_start', u)
    } catch (e) {}
  }

  const probeStart = Date.now()
  probePollTimer = setInterval(async () => {
    if (!showResolutionPicker.value || pendingUrl.value !== u) {
      stopProbing()
      return
    }
    try {
      const raw = await runBridge('probe_result')
      if (!raw) return
      let parsed = null
      try {
        parsed = JSON.parse(raw)
      } catch (e) {}
      if (!parsed) return
      if (parsed.url && parsed.url !== u) return

      if (parsed.status === 'ready') {
        stopProbing()
        isProbingResolutions.value = false
        probeThumb.value = parsed.thumbnail || ''
        probeSubs.value = Array.isArray(parsed.subtitles) ? parsed.subtitles : []
        if (parsed.resolutions && parsed.resolutions.length > 0) {
          resolutions.value = parsed.resolutions
        } else {
          resolutions.value = [...STANDARD_RESOLUTIONS]
        }
      } else if (parsed.status === 'error') {
        stopProbing()
        isProbingResolutions.value = false
        resolutions.value = [...STANDARD_RESOLUTIONS]
      } else if (Date.now() - probeStart > 25000) {
        stopProbing()
        isProbingResolutions.value = false
        resolutions.value = [...STANDARD_RESOLUTIONS]
      }
    } catch (e) {}
  }, 400)
}

async function startDownload() {
  if (!url.value.trim() || isProcessing.value) return

  if (!isOnline.value) {
    showToast('Device may be offline. Attempting download...', 'warning')
  }

  const clean = extractUrl(url.value)
  url.value = clean
  const u = clean

  if (selectedFormat.value === 'video' && needsResolutionPicker(u)) {
    pendingUrl.value = u
    sheetClosing.value = false
    showResolutionPicker.value = true
    startProbing(u)
    return
  }

  await doDownload(u, selectedFormat.value, null)
}

async function downloadWithResolution(r) {
  const targetUrl = pendingUrl.value
  dismissSheet()

  let extraArg = null
  if (r && r.height) {
    extraArg = `--height=${r.height}`
  } else if (r && r.format_id) {
    extraArg = `--format-id=${r.format_id}`
  }
  await doDownload(targetUrl, selectedFormat.value, extraArg)
}

async function pauseDownload(reason = '') {
  if (pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
  isProcessing.value = false
  task.value.status = 'paused'
  if (reason) {
    task.value.error = reason
  }
  saveActiveTaskToStorage(task.value)
  try {
    await runBridge('pause')
  } catch (e) {}
  showToast(reason ? `Paused: ${reason}` : 'Download paused', 'info')
  fetchLogs()
}

async function resumeDownload() {
  if (isProcessing.value) return
  if (!isOnline.value) {
    showToast('Device may be offline. Attempting resume...', 'warning')
  }
  const targetUrl = task.value.url || url.value
  if (!targetUrl) {
    showToast('No download URL found to resume', 'error')
    return
  }
  if (!url.value) {
    url.value = targetUrl
  }
  const fmt = task.value.fmt || selectedFormat.value || 'video'
  let extraArg = null
  if (task.value.height) {
    extraArg = `--height=${task.value.height}`
  } else if (task.value.format_id) {
    extraArg = `--format-id=${task.value.format_id}`
  }
  showToast('Resuming download...', 'info')
  await doDownload(targetUrl, fmt, extraArg, true )
}

async function cancelDownload() {
  if (pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
  task.value = {
    status: 'idle',
    percent: 0,
    speed: '',
    downloaded: '',
    total: '',
    title: '',
    file_path: '',
    error: '',
    url: '',
    fmt: 'video',
    format_id: '',
    height: ''
  }
  saveActiveTaskToStorage(null)
  isProcessing.value = false
  showToast('Download cancelled', 'info')

  try {
    await runBridge('cancel')
    fetchLogs()
  } catch (e) {
    showToast('Failed to cancel download', 'error')
  }
}

async function doDownload(u, fmt, extraArg, isResume = false) {
  isProcessing.value = true
  let fid = ''
  let ht = ''
  if (extraArg) {
    if (extraArg.startsWith('--format-id=')) fid = extraArg.replace('--format-id=', '')
    if (extraArg.startsWith('--height=')) ht = extraArg.replace('--height=', '')
  }

  if (isResume) {
    task.value.status = 'resolving'
    task.value.error = ''
    task.value.url = u
    task.value.fmt = fmt
    if (fid) task.value.format_id = fid
    if (ht) task.value.height = ht
  } else {
    task.value = {
      status: 'resolving',
      percent: 5,
      speed: '',
      eta: '',
      downloaded: '',
      total: '',
      title: u,
      file_path: '',
      error: '',
      url: u,
      fmt: fmt,
      format_id: fid,
      height: ht
    }
  }
  saveActiveTaskToStorage(task.value)

  showToast(isResume ? 'Resuming download...' : 'Starting download...', 'info')
  try {
    const bridgeArgs = [u, fmt]
    if (extraArg) bridgeArgs.push(extraArg)
    if (fmt === 'audio' && audioFormat.value) {
      bridgeArgs.push(`--audio-format=${audioFormat.value}`)
    }
    if (playlistMode.value) {
      bridgeArgs.push('--playlist')
      const s = parseInt(plStart.value, 10)
      const e = parseInt(plEnd.value, 10)
      if (s > 0) bridgeArgs.push(`--playlist-start=${s}`)
      if (e > 0) bridgeArgs.push(`--playlist-end=${e}`)
    }
    if (fmt === 'video' && subLangs.value && subLangs.value !== 'none') {
      bridgeArgs.push(`--sub-langs=${subLangs.value}`)
    }
    await runBridge('download', ...bridgeArgs)
    startPolling()
  } catch (e) {
    task.value.status = 'error'
    task.value.error = String(e)
    isProcessing.value = false
    saveActiveTaskToStorage(task.value)
    recordFailed(u, fmt, String(e), extraArg)
  }
}

function startPolling() {
  if (pollTimer) clearInterval(pollTimer)
  const pollStart = Date.now()
  // A bridge that keeps answering with nothing usable (empty output, a
  // timeout, a non-JSON line) used to leave this interval running forever and
  // the UI stuck in "processing". Give it a bounded number of consecutive
  // misses before declaring the task dead.
  let consecutiveMisses = 0
  const MAX_MISSES = 25  // ~10s at the 400ms interval
  const stopPollingWithError = (message) => {
    clearInterval(pollTimer)
    pollTimer = null
    isProcessing.value = false
    task.value.status = 'error'
    task.value.error = message
    showToast(message, 'error')
    saveActiveTaskToStorage(task.value)
    fetchLogs()
    processQueue()
  }

  pollTimer = setInterval(async () => {
    if (isPollingActive) return
    isPollingActive = true
    try {
      const raw = await runBridge('status')
      if (!raw) {
        consecutiveMisses++
        if (consecutiveMisses >= MAX_MISSES) {
          stopPollingWithError('Lost contact with HyperDL. Check the module is active and retry.')
        }
        return
      }
      if (raw === 'binary_not_found') {
        clearInterval(pollTimer)
        pollTimer = null
        isProcessing.value = false
        task.value.status = 'error'
        task.value.error = 'HyperDL binary not found. If you just installed the module, please reboot your device.'
        showToast('Module not activated: Reboot required', 'error')
        return
      }
      
      let parsed = null
      try {
        parsed = JSON.parse(raw)
      } catch (e) {
        parsed = null
      }
      if (!parsed || typeof parsed !== 'object') {
        consecutiveMisses++
        if (consecutiveMisses >= MAX_MISSES) {
          stopPollingWithError('Received malformed status from HyperDL. Retry the download.')
        }
        return
      }
      consecutiveMisses = 0

      task.value = { ...task.value, ...parsed }
      saveActiveTaskToStorage(task.value)

      if (parsed.status === 'completed') {
        clearInterval(pollTimer)
        pollTimer = null
        isProcessing.value = false
        saveActiveTaskToStorage(null)
        showToast('Download complete', 'success')
        fetchHistory()
        fetchLogs()
        processQueue()
      } else if (parsed.status === 'paused') {
        clearInterval(pollTimer)
        pollTimer = null
        isProcessing.value = false
        saveActiveTaskToStorage(task.value)
        showToast('Download paused', 'info')
        fetchLogs()
      } else if (parsed.status === 'error') {
        clearInterval(pollTimer)
        pollTimer = null
        isProcessing.value = false
        saveActiveTaskToStorage(task.value)
        const isNet = isNetworkError(parsed.error)
        showToast(isNet ? 'Network disconnected: Ready to resume' : (parsed.error || 'Download failed'), 'error')
        recordFailed(task.value.url, task.value.fmt, parsed.error, task.value.height ? `--height=${task.value.height}` : (task.value.format_id ? `--format-id=${task.value.format_id}` : null))
        fetchLogs()
        processQueue()
      } else if (parsed.status === 'idle') {
        clearInterval(pollTimer)
        pollTimer = null
        isProcessing.value = false
        saveActiveTaskToStorage(null)
        processQueue()
      } else if (parsed.status === 'resolving' && (Date.now() - pollStart > 50000)) {
        clearInterval(pollTimer)
        pollTimer = null
        isProcessing.value = false
        task.value.status = 'error'
        task.value.error = 'Connection timed out while resolving media. Platform may be slow or blocking requests.'
        showToast('Download timed out', 'error')
        saveActiveTaskToStorage(task.value)
        recordFailed(task.value.url, task.value.fmt, task.value.error, null)
        fetchLogs()
        processQueue()
      }
    } catch (e) {
    } finally {
      isPollingActive = false
    }
  }, 400)
}

const selectedFiles = ref(new Set())

const isAllSelected = computed(() => {
  return historyList.value.length > 0 && selectedFiles.value.size === historyList.value.length
})

function toggleSelect(path) {
  const s = new Set(selectedFiles.value)
  if (s.has(path)) {
    s.delete(path)
  } else {
    s.add(path)
  }
  selectedFiles.value = s
}

function toggleSelectAll() {
  if (isAllSelected.value) {
    selectedFiles.value = new Set()
  } else {
    selectedFiles.value = new Set(historyList.value.map(i => i.path))
  }
}

function clearSelection() {
  selectedFiles.value = new Set()
}

function handleItemClick(item) {
  if (selectedFiles.value.size > 0) {
    toggleSelect(item.path)
  } else if (isImageExt(item.ext)) {
    openPreview(item)
  } else {
    openMedia(item.path)
  }
}

async function deleteSelected() {
  const count = selectedFiles.value.size
  if (count === 0) return
  const ok = await showConfirm({
    title: 'Delete Media',
    message: `Are you sure you want to delete ${count} selected media file${count > 1 ? 's' : ''}?`,
    confirmText: 'Delete',
    isDestructive: true
  })
  if (!ok) return

  const paths = Array.from(selectedFiles.value)
  const prevList = [...historyList.value]
  const toDeleteSet = new Set(paths)
  historyList.value = historyList.value.filter(i => !toDeleteSet.has(i.path))
  selectedFiles.value = new Set()

  try {
    const raw = await runBridge('delete', ...paths)
    const res = parseBridgeJson(raw)
    if (!res || res.success !== true) {
      historyList.value = prevList
      showToast(res && res.error === 'path_outside_output_dir'
        ? 'Those files are outside the HyperDL folder and were not deleted.'
        : 'Failed to delete selected files', 'error')
      fetchHistory()
      return
    }
    const done = Number(res.deleted) || 0
    if (done < paths.length) {
      // The bridge deletes what it can and reports the count, so a partial
      // result must not be announced as a full success.
      historyList.value = prevList
      showToast(`Only ${done} of ${paths.length} files could be deleted`, 'warning')
      fetchHistory()
      return
    }
    showToast(`Deleted ${done} file${done > 1 ? 's' : ''}`, 'success')
    fetchHistory()
  } catch (e) {
    historyList.value = prevList
    showToast('Failed to delete selected files', 'error')
    fetchHistory()
  }
}

function decodeSourceUrl(item) {
  if (item.source_url) return item.source_url
  if (item.source_url_b64) {
    try { return atob(item.source_url_b64) } catch (e) { return '' }
  }
  return ''
}

async function copySourceLink(item) {
  const u = decodeSourceUrl(item)
  if (!u) return
  try {
    await navigator.clipboard.writeText(u)
    showToast('Link copied', 'success')
  } catch (e) {
    // Legacy WebView without async clipboard still needs this fallback.
    const ta = document.createElement('textarea')
    ta.value = u
    document.body.appendChild(ta)
    ta.select()
    try { document.execCommand('copy') } catch (_c) {}
    document.body.removeChild(ta)
    showToast('Link copied', 'success')
  }
}

function parseAlbumIndex(name) {
  const m = /^(.*)_(\d+)\.([^.]+)$/.exec(name || '')
  if (!m) return null
  return { base: m[1], idx: parseInt(m[2], 10) }
}

async function fetchHistory() {
  try {
    const raw = await runBridge('list')
    if (raw && raw.startsWith('[')) {
      const list = JSON.parse(raw)
      for (const it of list) {
        if (!it.source_url && it.source_url_b64) {
          try { it.source_url = atob(it.source_url_b64) } catch (e) { it.source_url = '' }
        }
      }
      const albKey = new Map()
      for (const it of list) {
        const p = parseAlbumIndex(it.name)
        albKey.set(it.path, p ? { group: (it.folder || '') + '|' + p.base, idx: p.idx } : null)
      }
      list.sort((a, b) => {
        const d = (b.mtime || 0) - (a.mtime || 0)
        if (d !== 0) return d
        const ka = albKey.get(a.path)
        const kb = albKey.get(b.path)
        if (ka && kb && ka.group === kb.group) return ka.idx - kb.idx
        return 0
      })
      historyList.value = list
      const currentPaths = new Set(historyList.value.map(i => i.path))
      selectedFiles.value = new Set([...selectedFiles.value].filter(p => currentPaths.has(p)))
      fetchStorageStats()
    }
  } catch (e) {}
}

const videoCount = computed(() => historyList.value.filter(i => isVideoExt(i.ext)).length)
const imageCount = computed(() => historyList.value.filter(i => isImageExt(i.ext)).length)
const audioCount = computed(() => historyList.value.filter(i => isAudioExt(i.ext)).length)

// Byte totals that back the library snapshot card. `bytes` comes from the
// native scan; fall back to 0 so a malformed row cannot poison the sum.
const libraryBytes = computed(() => historyList.value.reduce((s, i) => s + (Number(i.bytes) || 0), 0))
const videoBytes = computed(() => historyList.value.filter(i => isVideoExt(i.ext)).reduce((s, i) => s + (Number(i.bytes) || 0), 0))
const imageBytes = computed(() => historyList.value.filter(i => isImageExt(i.ext)).reduce((s, i) => s + (Number(i.bytes) || 0), 0))
const audioBytes = computed(() => historyList.value.filter(i => isAudioExt(i.ext)).reduce((s, i) => s + (Number(i.bytes) || 0), 0))

// Per-platform split of the library, keyed off the first path segment of the
// folder ("TikTok/uploader" -> "TikTok"). Weighted by size when sizes are
// known, otherwise by file count so the bars still read correctly.
const platformBreakdown = computed(() => {
  const useBytes = libraryBytes.value > 0
  const map = new Map()
  for (const it of historyList.value) {
    const name = platformOfFolder(it.folder)
    const row = map.get(name) || { name, names: [name], weight: 0, bytes: 0, count: 0 }
    row.weight += useBytes ? (Number(it.bytes) || 0) : 1
    row.bytes += Number(it.bytes) || 0
    row.count += 1
    map.set(name, row)
  }
  let rows = [...map.values()].sort((a, b) => b.weight - a.weight)
  if (rows.length > 6) {
    const folded = rows.slice(5)
    const other = folded.reduce(
      (a, r) => ({
        name: 'Other',
        names: [...a.names, ...r.names],
        weight: a.weight + r.weight,
        bytes: a.bytes + r.bytes,
        count: a.count + r.count
      }),
      { name: 'Other', names: [], weight: 0, bytes: 0, count: 0 }
    )
    rows = [...rows.slice(0, 5), other]
  }
  const total = rows.reduce((s, r) => s + r.weight, 0) || 1
  return rows.map(r => ({ ...r, pct: Math.min(100, Math.max(3, Math.round((r.weight / total) * 100))) }))
})

const albumMap = computed(() => {
  const groups = new Map()
  for (const it of historyList.value) {
    const p = parseAlbumIndex(it.name)
    if (!p) continue
    const key = (it.folder || '') + '|' + p.base
    if (!groups.has(key)) groups.set(key, [])
    groups.get(key).push({ path: it.path, idx: p.idx })
  }
  const out = new Map()
  for (const arr of groups.values()) {
    if (arr.length < 2) continue
    arr.sort((a, b) => a.idx - b.idx)
    arr.forEach((e, i) => out.set(e.path, (i + 1) + '/' + arr.length))
  }
  return out
})

const filteredHistoryList = computed(() => {
  let list = historyList.value
  if (selectedCategory.value === 'video') {
    list = list.filter(i => isVideoExt(i.ext))
  } else if (selectedCategory.value === 'image') {
    list = list.filter(i => isImageExt(i.ext))
  } else if (selectedCategory.value === 'audio') {
    list = list.filter(i => isAudioExt(i.ext))
  }
  if (selectedPlatform.value) {
    const row = platformBreakdown.value.find(r => r.name === selectedPlatform.value)
    const names = row ? row.names : [selectedPlatform.value]
    list = list.filter(i => names.includes(platformOfFolder(i.folder)))
  }

  const q = (searchQuery.value || '').trim().toLowerCase()
  if (q) {
    list = list.filter(i => (i.name || '').toLowerCase().includes(q) || (i.folder || '').toLowerCase().includes(q) || (decodeSourceUrl(i) || '').toLowerCase().includes(q))
  }

  if (sortOrder.value === 'oldest') {
    return [...list].sort((a, b) => (a.mtime || 0) - (b.mtime || 0))
  }
  if (sortOrder.value === 'largest') {
    return [...list].sort((a, b) => (b.bytes || 0) - (a.bytes || 0))
  }
  if (sortOrder.value === 'name') {
    return [...list].sort((a, b) => String(cleanDisplayName(a.name)).localeCompare(String(cleanDisplayName(b.name))))
  }
  return list
})

const sortOrder = ref('newest')
try {
  const savedSort = localStorage.getItem('hyperdl_sort')
  if (savedSort === 'oldest' || savedSort === 'largest' || savedSort === 'name' || savedSort === 'newest') {
    sortOrder.value = savedSort
  }
} catch (e) {}
function setSortOrder(v) {
  sortOrder.value = v
  try { localStorage.setItem('hyperdl_sort', v) } catch (e) {}
}

function clearSearchAndFilter() {
  searchQuery.value = ''
  selectedCategory.value = 'all'
  selectedPlatform.value = ''
}

function togglePlatformFilter(name) {
  selectedPlatform.value = selectedPlatform.value === name ? '' : name
}

const hasActiveFilter = computed(() =>
  selectedCategory.value !== 'all' || !!selectedPlatform.value || !!(searchQuery.value || '').trim()
)

const activeFilterSummary = computed(() => {
  const parts = []
  if (selectedPlatform.value) parts.push('platform ' + selectedPlatform.value)
  if (selectedCategory.value !== 'all') parts.push(selectedCategory.value)
  const q = (searchQuery.value || '').trim()
  if (q) parts.push('"' + q + '"')
  return parts.join(' · ')
})

const storageBarPercent = computed(() => {
  if (!storageStats.value.total_bytes || storageStats.value.total_bytes <= 0) return 0
  const used = storageStats.value.total_bytes - storageStats.value.free_bytes
  const pct = (used / storageStats.value.total_bytes) * 100
  return Math.min(Math.max(pct, 2), 100).toFixed(1)
})

async function fetchStorageStats() {
  try {
    const raw = await runBridge('storage_info')
    const stats = parseBridgeJson(raw)
    if (stats) {
      storageStats.value = stats
      if (storageStats.value.free_size) {
        storageFree.value = storageStats.value.free_size
      }
    }
  } catch (e) {}
}

async function cleanJunk() {
  if (isCleaningJunk.value) return
  isCleaningJunk.value = true
  try {
    const raw = await runBridge('clean_junk')
    const res = parseBridgeJson(raw)
    if (!res) {
      showToast('Failed to clean storage: no response from HyperDL', 'error')
      return
    }
    if (res.success === false) {
      showToast('Cleanup failed: ' + (res.error || 'unknown error'), 'error')
      return
    }
    if (res.deleted > 0) {
      showToast(`Cleaned ${res.deleted} junk file${res.deleted > 1 ? 's' : ''} (${res.freed_size} freed)`, 'success')
    } else {
      showToast('Storage is clean! No junk files found.', 'info')
    }
    await fetchStorageStats()
    await fetchHistory()
  } catch (e) {
    showToast('Failed to clean storage', 'error')
  } finally {
    isCleaningJunk.value = false
  }
}

async function checkClipboardSniffer() {
  let text = ''
  if (typeof navigator !== 'undefined' && navigator.clipboard && navigator.clipboard.readText) {
    try {
      text = await navigator.clipboard.readText()
    } catch (e) {}
  }

  if (!text) {
    try {
      const raw = await runBridge('get_clipboard')
      const parsed = parseBridgeJson(raw)
      if (parsed && parsed.clipboard_b64) {
        text = base64DecodeUtf8(parsed.clipboard_b64)
      }
    } catch (e) {}
  }

  if (!text) return
  const foundUrl = extractUrl(text)
  if (foundUrl && foundUrl.startsWith('http') && foundUrl !== url.value && foundUrl !== (task.value && task.value.url) && foundUrl !== lastDismissedClipUrl.value) {
    detectedClipUrl.value = foundUrl
  } else if (foundUrl === url.value || (task.value && foundUrl === task.value.url)) {
    detectedClipUrl.value = ''
  }
}

function onVisibilityChange() {
  if (typeof document !== 'undefined' && document.visibilityState === 'visible') {
    checkClipboardSniffer()
    checkActiveTask()
  }
}

function applyClipUrl(autoStart = false, format = null) {
  if (detectedClipUrl.value) {
    url.value = detectedClipUrl.value
    if (format) {
      selectedFormat.value = format
    }
    prefetchProbe(url.value)
    detectedClipUrl.value = ''
    if (autoStart) {
      nextTick(() => {
        startDownload()
      })
    }
  }
}

function dismissClipUrl() {
  lastDismissedClipUrl.value = detectedClipUrl.value
  detectedClipUrl.value = ''
}

const previewImagesList = computed(() => {
  return filteredHistoryList.value.filter(i => isImageExt(i.ext))
})

const currentImageIndex = computed(() => {
  if (!previewModal.value.item || !previewModal.value.isImage) return -1
  return previewImagesList.value.findIndex(i => i.path === previewModal.value.item.path)
})

async function fetchPreviewPayload(item) {
  const raw = await runBridge('preview', item.path)
  const res = parseBridgeJson(raw)
  if (res) {
    if (res.success && res.data) return { ok: true, data: res.data }
    if (res.error === 'too_large') return { ok: false, error: `File size is ${res.size || item.size}. Tap 'Open in app' to view.` }
    return { ok: false, error: 'Preview not available for this image.' }
  }
  return { ok: false, error: 'Could not generate preview.' }
}

function prunePreviewCache() {
  const list = previewImagesList.value
  const idx = currentImageIndex.value
  const keep = new Set()
  for (const ni of [idx - 1, idx, idx + 1]) {
    if (ni >= 0 && ni < list.length) keep.add(list[ni].path)
  }
  for (const key of [...previewCache.value.keys()]) {
    if (!keep.has(key)) previewCache.value.delete(key)
  }
}

function preloadPreviewNeighbors() {
  const list = previewImagesList.value
  const idx = currentImageIndex.value
  if (idx === -1) return
  for (const ni of [idx - 1, idx + 1]) {
    if (ni < 0 || ni >= list.length) continue
    const it = list[ni]
    if (previewCache.value.has(it.path)) continue
    runBridge('preview', it.path).then(raw => {
      try {
        const res = JSON.parse(raw)
        if (res && res.success && res.data) previewCache.value.set(it.path, res.data)
      } catch (e) {}
    }).catch(() => {})
  }
}

async function openPreview(item, opts = {}) {
  if (!item || !item.path) return
  const ext = (item.ext || '').toLowerCase()
  if (!isImageExt(ext)) {
    openMedia(item.path)
    return
  }

  const keepCurrent = !!opts.keepCurrent && previewModal.value.show
  previewClosing.value = false
  previewModal.value = {
    show: true,
    item,
    isImage: true
  }
  previewError.value = ''
  previewNavLoading.value = false

  const cached = previewCache.value.get(item.path)
  if (cached) {
    previewData.value = cached
    previewLoading.value = false
    preloadPreviewNeighbors()
    return
  }

  if (!keepCurrent) {
    previewData.value = ''
  }
  previewLoading.value = true

  try {
    const res = await fetchPreviewPayload(item)
    if (previewModal.value.item?.path !== item.path) return
    if (res.ok) {
      previewData.value = res.data
      previewCache.value.set(item.path, res.data)
      prunePreviewCache()
      preloadPreviewNeighbors()
    } else {
      if (!keepCurrent) previewData.value = ''
      previewError.value = res.error
    }
  } catch (e) {
    if (previewModal.value.item?.path !== item.path) return
    if (!keepCurrent) previewData.value = ''
    previewError.value = 'Failed to load preview.'
  } finally {
    if (previewModal.value.item?.path === item.path) {
      previewLoading.value = false
      previewNavLoading.value = false
    }
  }
}

function closePreview() {
  if (!previewModal.value.show || previewClosing.value) return
  previewClosing.value = true
  previewNavLoading.value = false
  clearTimeout(previewCloseTimer)
  previewCloseTimer = setTimeout(() => {
    previewModal.value.show = false
    previewModal.value.item = null
    previewData.value = ''
    previewError.value = ''
    previewCache.value.clear()
    previewClosing.value = false
  }, 280)
}

function navigatePreview(direction) {
  if (previewNavLoading.value) return
  const list = previewImagesList.value
  const curIdx = currentImageIndex.value
  if (curIdx === -1 || list.length <= 1) return
  const nextIdx = curIdx + direction
  if (nextIdx >= 0 && nextIdx < list.length) {
    previewNavLoading.value = true
    openPreview(list[nextIdx], { keepCurrent: true })
  }
}

let previewTouchX = null
function onPreviewTouchStart(e) {
  const t = e.changedTouches && e.changedTouches[0]
  previewTouchX = t ? t.clientX : null
}
function onPreviewTouchEnd(e) {
  const t = e.changedTouches && e.changedTouches[0]
  if (!t || previewTouchX === null || previewTouchX === undefined) return
  const dx = t.clientX - previewTouchX
  previewTouchX = null
  if (Math.abs(dx) < 40) return
  navigatePreview(dx < 0 ? 1 : -1)
}

async function deleteFromPreview() {
  const item = previewModal.value.item
  if (!item) return
  closePreview()
  await deleteItem(item)
}

const cookieAccounts = computed(() => {
  const text = (cookiesText.value || '').toLowerCase()
  const raw = cookiesText.value || ''

  let igActive = text.includes('instagram.com') && (text.includes('sessionid') || text.includes('ds_user_id'))
  let igDetail = 'Not configured'
  if (igActive) {
    const idMatch = raw.match(/ds_user_id\s+([0-9]+)/i) || raw.match(/ds_user_id=([0-9]+)/i)
    igDetail = idMatch ? `User ID: ${idMatch[1]}` : 'Session active'
  }

  let ttActive = text.includes('tiktok.com') && (text.includes('sessionid') || text.includes('mstoken'))
  let ttDetail = ttActive ? 'Session active' : 'Not configured'

  let ytActive = (text.includes('youtube.com') || text.includes('google.com')) && (text.includes('login_info') || text.includes('sapisid') || text.includes('sid'))
  let ytDetail = ytActive ? 'Session active' : 'Not configured'

  let xActive = (text.includes('twitter.com') || text.includes('x.com')) && (text.includes('auth_token') || text.includes('ct0'))
  let xDetail = xActive ? 'Auth token active' : 'Not configured'

  let fbActive = text.includes('facebook.com') && (text.includes('c_user') || text.includes('xs'))
  let fbDetail = 'Not configured'
  if (fbActive) {
    const fbMatch = raw.match(/c_user\s+([0-9]+)/i) || raw.match(/c_user=([0-9]+)/i)
    fbDetail = fbMatch ? `User ID: ${fbMatch[1]}` : 'Session active'
  }

  let pinActive = text.includes('pinterest.com') && (text.includes('_auth') || text.includes('_pinterest_sess'))
  let pinDetail = pinActive ? 'Session active' : 'Not configured'

  let redditActive = text.includes('reddit.com') && text.includes('reddit_session')
  let redditDetail = redditActive ? 'Session active' : 'Not configured'

  return [
    { id: 'instagram', name: 'Instagram', icon: 'instagram', active: igActive, detail: igDetail },
    { id: 'tiktok', name: 'TikTok', icon: 'tiktok', active: ttActive, detail: ttDetail },
    { id: 'youtube', name: 'YouTube', icon: 'youtube', active: ytActive, detail: ytDetail },
    { id: 'x', name: 'X (Twitter)', icon: 'x', active: xActive, detail: xDetail },
    { id: 'facebook', name: 'Facebook', icon: 'facebook', active: fbActive, detail: fbDetail },
    { id: 'pinterest', name: 'Pinterest', icon: 'pinterest', active: pinActive, detail: pinDetail },
    { id: 'reddit', name: 'Reddit', icon: 'reddit', active: redditActive, detail: redditDetail }
  ]
})

async function deleteItem(item) {
  const ok = await showConfirm({
    title: 'Delete File',
    message: `Are you sure you want to delete "${item.name}"?`,
    confirmText: 'Delete',
    isDestructive: true
  })
  if (!ok) return

  const prevList = [...historyList.value]
  historyList.value = historyList.value.filter(i => i.path !== item.path)
  const s = new Set(selectedFiles.value)
  s.delete(item.path)
  selectedFiles.value = s

  try {
    await runBridge('delete', item.path)
    showToast('File deleted', 'success')
    fetchHistory()
  } catch (e) {
    historyList.value = prevList
    showToast('Failed to delete file', 'error')
    fetchHistory()
  }
}

const openingPath = ref(null)
const openingFolder = ref(false)

async function openMedia(filePath) {
  if (!filePath || openingPath.value) return
  openingPath.value = filePath
  showToast('Opening media...', 'info')
  try {
    const res = await openMediaFile(filePath)
    if (res && !res.ok) {
      showToast(openFailureMessage(res.error), 'error')
    }
  } catch (e) {
    showToast('Failed to open media', 'error')
  } finally {
    openingPath.value = null
  }
}

async function openMediaFolder() {
  if (openingFolder.value) return
  openingFolder.value = true
  showToast('Opening folder...', 'info')
  try {
    const res = await openFolder()
    if (res && !res.ok) {
      showToast(openFailureMessage(res.error), 'error')
    }
  } catch (e) {
    showToast('Failed to open folder', 'error')
  } finally {
    openingFolder.value = false
  }
}

function openFailureMessage(err) {
  const code = String(err || '')
  if (code === 'binary_not_found') {
    return 'HyperDL is not active. Reboot your device after installing the module.'
  }
  if (code === 'path_outside_output_dir') {
    return 'This file is outside the HyperDL download folder and cannot be opened.'
  }
  if (code === 'missing_path') {
    return 'No file path was provided.'
  }
  if (code === 'empty_response') {
    return 'No response from HyperDL. Try reloading the app.'
  }
  return 'Unable to open: ' + (code || 'unknown error')
}

async function toggleAutoDl() {
  const nextState = !autoDl.value
  autoDl.value = nextState
  try {
    await runBridge('toggle_autodl', nextState ? '1' : '0')
    showToast(nextState ? 'Clipboard monitor enabled' : 'Clipboard monitor disabled', 'success')
  } catch (e) {
    autoDl.value = !nextState
    showToast('Failed to update setting', 'error')
  }
}

async function loadCookies() {
  try {
    const raw = await runBridge('get_cookies')
    const res = parseBridgeJson(raw)
    if (res) {
      cookiesActive.value = !!res.exists
      cookiesLines.value = res.lines || 0
      if (res.content_b64) {
        cookiesText.value = base64DecodeUtf8(res.content_b64)
      }
    }
  } catch (e) {}
}

async function saveCookies() {
  try {
    const b64 = base64EncodeUtf8(cookiesText.value.trim())
    const raw = await runBridge('save_cookies', b64)
    const res = parseBridgeJson(raw)
    if (!res) {
      showToast('Failed to save cookies: no response from HyperDL', 'error')
      return
    }
    if (res.success !== true) {
      const reason = res.error === 'decode_failed'
        ? 'Cookies could not be decoded. Paste the cookie text again.'
        : (res.error === 'open_failed'
          ? 'Cookies could not be written to storage.'
          : 'Cookies were not saved.')
      showToast(reason, 'error')
      return
    }
    cookiesActive.value = (res.lines > 0)
    cookiesLines.value = res.lines || 0
    showToast(res.lines > 0 ? 'Cookies saved' : 'Cookies cleared', 'success')
  } catch (e) {
    showToast('Failed to save cookies', 'error')
  }
}

async function pasteCookiesClipboard() {
  let text = ''
  if (typeof navigator !== 'undefined' && navigator.clipboard && navigator.clipboard.readText) {
    try {
      text = await navigator.clipboard.readText()
    } catch (e) {}
  }
  if (text && text.trim()) {
    cookiesText.value = text.trim()
    showToast('Cookies pasted', 'success')
    return
  }
  showToast('Tap & hold text box to paste', 'info')
}

async function clearCookies() {
  const ok = await showConfirm({
    title: 'Clear Cookies',
    message: 'Are you sure you want to clear all stored cookies?',
    confirmText: 'Clear',
    isDestructive: true
  })
  if (!ok) return
  try {
    await runBridge('clear_cookies')
    cookiesText.value = ''
    cookiesActive.value = false
    cookiesLines.value = 0
    showToast('Cookies cleared', 'success')
  } catch (e) {
    showToast('Failed to clear cookies', 'error')
  }
}

async function fetchLogs() {
  try {
    const logs = await runBridge('get_logs')
    logContent.value = logs || 'No log entries recorded yet.'
    if (logAutoScroll.value) {
      nextTick(() => {
        if (terminalCard.value) {
          terminalCard.value.scrollTop = terminalCard.value.scrollHeight
        }
      })
    }
  } catch (e) {
    logContent.value = 'Failed to load console logs.'
  }
}

async function copyLogs() {
  if (!logContent.value || logContent.value === 'No log entries recorded yet.') {
    showToast('No logs to copy', 'info')
    return
  }
  try {
    if (typeof navigator !== 'undefined' && navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(logContent.value)
      showToast('Logs copied to clipboard', 'success')
      return
    }
  } catch (e) {}
  showToast('Copied to clipboard', 'success')
}

async function clearLogs() {
  const ok = await showConfirm({
    title: 'Clear Activity Logs',
    message: 'Are you sure you want to clear all activity logs?',
    confirmText: 'Clear',
    isDestructive: true
  })
  if (!ok) return
  try {
    await runBridge('clear_logs')
    logContent.value = 'No log entries recorded yet.'
    showToast('Logs cleared', 'success')
  } catch (e) {
    showToast('Failed to clear logs', 'error')
  }
}

async function loadSystemInfo() {
  try {
    const raw = await runBridge('info')
    const info = parseBridgeJson(raw)
    if (info) {
      storageFree.value = info.storage_free || ''
      sysInfo.value = info
      cookiesActive.value = !!info.has_cookies
      if (info.audio_format) {
        audioFormat.value = info.audio_format
        try { localStorage.setItem('hyperdl_audio_fmt', info.audio_format) } catch (e) {}
      }
    }

    const autoRaw = await runBridge('get_autodl')
    const autoInfo = parseBridgeJson(autoRaw)
    if (autoInfo) autoDl.value = !!autoInfo.autodl
  } catch (e) {}
}

async function checkActiveTask() {
  try {
    const raw = await runBridge('status')
    if (raw && raw !== 'binary_not_found') {
      let parsed = null
      try {
        parsed = JSON.parse(raw)
      } catch (e) {}

      if (parsed && typeof parsed === 'object') {
        if (parsed.status === 'downloading' || parsed.status === 'resolving') {
          task.value = { ...task.value, ...parsed }
          if (parsed.url && !url.value) url.value = parsed.url
          isProcessing.value = true
          startPolling()
          saveActiveTaskToStorage(task.value)
          return
        } else if (parsed.status === 'paused') {
          task.value = { ...task.value, ...parsed }
          if (parsed.url && !url.value) url.value = parsed.url
          isProcessing.value = false
          saveActiveTaskToStorage(task.value)
          return
        } else if (parsed.status === 'idle' || parsed.status === 'completed') {
          saveActiveTaskToStorage(null)
          return
        }
      }
    }
  } catch (e) {}

  const saved = loadActiveTaskFromStorage()
  if (saved && (saved.status === 'downloading' || saved.status === 'resolving' || saved.status === 'paused')) {
    task.value = {
      ...saved,
      status: 'paused',
      error: saved.error || 'Interrupted by device restart. Tap Resume to continue.'
    }
    if (saved.url && !url.value) url.value = saved.url
    isProcessing.value = false
  }
}

onMounted(() => {
  if (typeof window !== 'undefined') {
    window.addEventListener('online', handleOnline)
    window.addEventListener('offline', handleOffline)
    window.addEventListener('resize', handleViewportResize)
    window.addEventListener('focus', handleFocus)
  }
  if (typeof document !== 'undefined') {
    document.addEventListener('visibilitychange', onVisibilityChange)
  }
  loadSystemInfo()
  fetchHistory()
  loadCookies()
  fetchLogs()
  checkActiveTask()
  fetchStorageStats()
  checkClipboardSniffer()
  checkVaultStatus()
  loadNotifyMode()
  loadVaultDomains()
  nextTick(() => {
    switchTab(activeTab.value, false)
  })
})

onUnmounted(() => {
  if (typeof window !== 'undefined') {
    window.removeEventListener('online', handleOnline)
    window.removeEventListener('offline', handleOffline)
    window.removeEventListener('resize', handleViewportResize)
    window.removeEventListener('focus', handleFocus)
  }
  if (typeof document !== 'undefined') {
    document.removeEventListener('visibilitychange', onVisibilityChange)
  }
  if (pollTimer) clearInterval(pollTimer)
  if (toastTimer) clearTimeout(toastTimer)
  if (scrollDebounceTimer) clearTimeout(scrollDebounceTimer)
})
</script>

<style scoped>
.offline-notice-box {
  display: flex;
  align-items: center;
  gap: 8px;
  background: var(--surface-container-low);
  border: 1px solid var(--surface-container-high);
  border-left: 3px solid var(--error);
  border-radius: 8px;
  padding: 8px 12px;
  margin-bottom: 12px;
  font-size: 11px;
  color: var(--on-surface-variant);
  line-height: 1.4;
}

@keyframes rise-in {
  from {
    opacity: 0;
    transform: translateY(10px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

@keyframes soft-fade {
  from {
    opacity: 0;
  }
  to {
    opacity: 1;
  }
}

.rise-in {
  animation: rise-in 0.75s cubic-bezier(0.16, 1, 0.3, 1) backwards;
}

.soft-fade-in {
  animation: soft-fade 1s ease-out backwards;
}

.action-rise-enter-active {
  transition: opacity 0.75s cubic-bezier(0.16, 1, 0.3, 1), transform 0.75s cubic-bezier(0.16, 1, 0.3, 1);
}

.action-rise-enter-from {
  opacity: 0;
  transform: translateY(10px) scale(0.98);
}

.action-rise-leave-active {
  transition: opacity 0.35s ease, transform 0.35s ease;
}

.action-rise-leave-to {
  opacity: 0;
  transform: translateY(6px) scale(0.98);
}

.stagger-in {
  animation: rise-in 0.75s cubic-bezier(0.16, 1, 0.3, 1) backwards;
}

.md3-list-group > .stagger-in:nth-child(2) {
  animation-delay: 0.06s;
}

.md3-list-group > .stagger-in:nth-child(3) {
  animation-delay: 0.12s;
}

.md3-list-group > .stagger-in:nth-child(4) {
  animation-delay: 0.18s;
}

.md3-list-group > .stagger-in:nth-child(5) {
  animation-delay: 0.24s;
}

.md3-list-group > .stagger-in:nth-child(n+6) {
  animation-delay: 0.3s;
}

@keyframes sheet-up {
  from {
    opacity: 0;
    transform: translateY(48px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

@keyframes sheet-down {
  from {
    opacity: 1;
    transform: translateY(0);
  }
  to {
    opacity: 0;
    transform: translateY(48px);
  }
}

@keyframes overlay-in {
  from {
    opacity: 0;
  }
  to {
    opacity: 1;
  }
}

@keyframes overlay-out {
  from {
    opacity: 1;
  }
  to {
    opacity: 0;
  }
}

@keyframes dialog-out {
  from {
    opacity: 1;
    transform: scale(1) translateY(0);
  }
  to {
    opacity: 0;
    transform: scale(0.96) translateY(4px);
  }
}

.sheet-overlay {
  animation: overlay-in 0.5s ease-out;
}

.sheet-overlay.closing {
  animation: overlay-out 0.3s ease-in forwards;
}

.sheet-panel {
  animation: sheet-up 0.75s cubic-bezier(0.16, 1, 0.3, 1) backwards;
}

.sheet-overlay.closing .sheet-panel {
  animation: sheet-down 0.3s ease-in forwards;
}

.dialog-backdrop {
  animation: overlay-in 0.5s ease-out;
}

.dialog-backdrop.closing {
  animation: overlay-out 0.3s ease-in forwards;
}

.dialog-backdrop.closing .dialog-card {
  animation: dialog-out 0.3s ease-in forwards;
}

.preview-backdrop {
  animation: overlay-in 0.5s ease-out;
}

.preview-backdrop.closing {
  animation: overlay-out 0.3s ease-in forwards;
}

.preview-backdrop.closing .preview-card {
  animation: dialog-out 0.3s ease-in forwards;
}

.swap-fade-in {
  display: inline-block;
  animation: soft-fade 0.3s ease-out backwards;
}

.platform-notice-box {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  background: var(--surface-container-low);
  border: 1px solid var(--surface-container-high);
  border-left: 3px solid var(--secondary);
  border-radius: 8px;
  padding: 8px 12px;
  margin-top: 10px;
  font-size: 11px;
  color: var(--on-surface-variant);
  line-height: 1.5;
}

.tabs-control {
  display: flex;
  background: var(--surface-container-low);
  border: 1px solid var(--outline-variant);
  border-radius: 16px;
  padding: 4px;
  gap: 4px;
}

.tab-btn {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 10px 12px;
  border-radius: 12px;
  border: none;
  background: transparent;
  color: var(--on-surface-variant);
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
  user-select: none;
  transition: transform 0.12s cubic-bezier(0.2, 0, 0, 1), background-color 0.15s ease, color 0.15s ease;
  will-change: transform;
}

.tab-btn:active {
  transform: scale(0.96);
}

.tab-btn.active {
  background: var(--primary);
  color: var(--on-primary);
  font-weight: 700;
  box-shadow: var(--shadow-1);
}

.cookies-textarea {
  width: 100%;
  height: 140px;
  background: var(--surface-container-low);
  border: 1px solid var(--outline-variant);
  border-radius: 12px;
  color: var(--on-surface);
  font-family: inherit;
  font-size: 11px;
  line-height: 1.4;
  padding: 10px;
  resize: vertical;
  outline: none;
  transition: border-color 0.2s ease, filter 0.45s ease;
}

.cookies-textarea:focus {
  border-color: var(--primary);
}

.guide-steps {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-top: 6px;
}

.guide-step {
  display: flex;
  align-items: flex-start;
  gap: 10px;
}

.step-num {
  width: 20px;
  height: 20px;
  border-radius: 50%;
  background: var(--surface-container-high);
  border: 1px solid var(--outline-variant);
  color: var(--on-surface);
  font-size: 11px;
  font-weight: 600;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  margin-top: 1px;
}

.step-desc {
  font-size: 12px;
  color: var(--on-surface-variant);
  line-height: 1.5;
}

.terminal-card {
  background: var(--surface-container-lowest);
  border: 1px solid var(--surface-container-high);
  border-radius: 12px;
  padding: 12px;
  max-height: 260px;
  overflow-y: auto;
}

.log-filter-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
}

.log-autoscroll {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  color: var(--on-surface-variant);
  flex-shrink: 0;
  cursor: pointer;
  user-select: none;
}

.log-autoscroll input {
  width: 14px;
  height: 14px;
  accent-color: var(--primary);
}

.log-empty {
  font-size: 11px;
  color: var(--on-surface-variant);
  padding: 12px 4px;
  line-height: 1.5;
}

.log-rows {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.log-row {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 5px 8px;
  border-radius: 8px;
  background: transparent;
}

.log-row.log-error {
  background: rgba(255, 107, 107, 0.08);
}

.log-row.log-warnings {
  background: rgba(255, 196, 0, 0.07);
}

.log-row.log-success {
  background: rgba(99, 219, 142, 0.07);
}

.log-dot {
  width: 6px;
  height: 6px;
  border-radius: 3px;
  margin-top: 5px;
  flex-shrink: 0;
  background: var(--on-surface-variant);
}

.log-error .log-dot {
  background: #ff6b6b;
}

.log-warnings .log-dot {
  background: #ffc400;
}

.log-success .log-dot {
  background: #63db8e;
}

.log-info .log-dot {
  background: var(--primary);
}

.log-text {
  flex: 1;
  min-width: 0;
  font-size: 11px;
  line-height: 1.5;
  color: var(--on-surface);
  white-space: pre-wrap;
  word-break: break-word;
}

.log-error .log-text {
  color: #ff9d9d;
}

.log-warnings .log-text {
  color: var(--on-surface);
}

.toast-fade-enter-active,
.toast-fade-leave-active {
  transition: opacity 0.15s ease, transform 0.15s ease;
}

.toast-fade-enter-from {
  opacity: 0;
  transform: translate(-50%, 8px) scale(0.97);
}

.toast-fade-enter-to,
.toast-fade-leave-from {
  opacity: 1;
  transform: translate(-50%, 0) scale(1);
}

.toast-fade-leave-to {
  opacity: 0;
  transform: translate(-50%, 4px) scale(0.97);
}

.sheet-overlay {
  position: fixed;
  inset: 0;
  z-index: 100;
  background: rgba(0, 0, 0, 0.75);
  display: flex;
  align-items: flex-end;
  justify-content: center;
}

.sheet-panel {
  width: 100%;
  max-width: 520px;
  background: var(--surface-container);
  border-top-left-radius: 24px;
  border-top-right-radius: 24px;
  border: 1px solid var(--surface-container-high);
  border-bottom: none;
  padding: 18px 16px calc(24px + var(--window-inset-bottom, 0px)) 16px;
  max-height: 75vh;
  display: flex;
  flex-direction: column;
}

.icon-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  border-radius: 50%;
  border: none;
  background: var(--surface-container-high);
  color: var(--on-surface-variant);
  cursor: pointer;
  transition: transform 0.12s cubic-bezier(0.2, 0, 0, 1), background-color 0.15s ease;
  will-change: transform;
}

.icon-btn:active {
  transform: scale(0.92);
}

.spin-loader {
  animation: spin 1s linear infinite;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: var(--primary);
}

@keyframes spin {
  from { transform: rotate(0deg); }
  to { transform: rotate(360deg); }
}

@keyframes shimmer {
  0% { background-position: 200% 0; }
  100% { background-position: -200% 0; }
}

.res-badge {
  display: inline-block;
  font-size: 10px;
  font-weight: 700;
  padding: 1px 5px;
  border-radius: 4px;
  background: var(--surface-container-high);
  color: var(--primary);
  border: 1px solid var(--outline-variant);
  margin-right: 2px;
}

.fps-tag {
  font-size: 11px;
  color: var(--on-surface-variant);
  font-weight: 500;
}

.resolution-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  overflow-y: auto;
  padding-right: 2px;
  scrollbar-width: thin;
  animation: res-list-fade 0.2s cubic-bezier(0.16, 1, 0.3, 1);
}

@keyframes res-list-fade {
  from {
    opacity: 0;
    transform: translateY(4px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

.resolution-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 16px;
  border-radius: 12px;
  background: var(--surface-container-low);
  border: 1px solid var(--outline-variant);
  color: var(--on-surface);
  cursor: pointer;
  user-select: none;
  transition: background-color 0.15s ease, border-color 0.15s ease;
  width: 100%;
  text-align: left;
}

.resolution-row:hover {
  background: var(--surface-container-high);
  border-color: var(--primary);
}

.resolution-row:active {
  transform: scale(0.98);
  background: var(--surface-container-highest);
}

.res-label {
  font-size: 13px;
  font-weight: 600;
  color: var(--on-surface);
  display: flex;
  align-items: center;
  gap: 6px;
}

.res-size {
  font-size: 12px;
  color: var(--on-surface-variant);
  font-weight: 500;
}

.progress-fill.indeterminate {
  background: linear-gradient(90deg, var(--surface-container-high) 0%, var(--primary) 50%, var(--surface-container-high) 100%);
  background-size: 200% 100%;
  animation: progress-shimmer 1.4s infinite ease-in-out;
}

@keyframes progress-shimmer {
  0% { background-position: 200% 0; }
  100% { background-position: -200% 0; }
}

.custom-checkbox {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  user-select: none;
  margin: 0;
  position: relative;
}

.custom-checkbox input {
  position: absolute;
  opacity: 0;
  cursor: pointer;
  height: 0;
  width: 0;
}

.checkbox-box {
  width: 18px;
  height: 18px;
  border-radius: 4px;
  border: 1.5px solid var(--outline);
  background: var(--surface-container);
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--on-primary);
  transition: background-color 0.15s ease, border-color 0.15s ease, color 0.15s ease;
}

.custom-checkbox input:checked ~ .checkbox-box {
  background: var(--primary);
  border-color: var(--primary);
  color: var(--on-primary);
}

.row-selected {
  background: rgba(255, 255, 255, 0.05);
}

.dialog-backdrop {
  position: fixed;
  top: 0;
  left: 0;
  width: 100vw;
  height: 100vh;
  background: rgba(0, 0, 0, 0.75);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 9999;
  padding: 24px;
  touch-action: none;
}

.dialog-card {
  background: var(--surface-container-high);
  border: 1px solid var(--outline-variant);
  border-radius: 20px;
  padding: 20px;
  width: 100%;
  max-width: 320px;
  box-shadow: 0 16px 36px rgba(0, 0, 0, 0.65);
  animation: dialog-pop 0.24s cubic-bezier(0.16, 1, 0.3, 1);
  will-change: transform, opacity;
}

@keyframes dialog-pop {
  from {
    opacity: 0;
    transform: scale(0.96) translateY(4px);
  }
  to {
    opacity: 1;
    transform: scale(1) translateY(0);
  }
}

.tab-pane {
  flex: 0 0 100%;
  width: 100%;
  min-width: 100%;
  max-width: 100%;
  height: 100%;
  overflow-y: auto;
  scroll-snap-align: start;
  scroll-snap-stop: always;
  box-sizing: border-box;
  padding: 14px 16px calc(24px + var(--window-inset-bottom, 0px)) 16px;
  -webkit-overflow-scrolling: touch;
  overscroll-behavior-y: contain;
  scrollbar-width: none;
}

.tab-pane::-webkit-scrollbar {
  display: none;
}

.dialog-title {
  font-size: 15px;
  font-weight: 600;
  color: var(--on-surface);
  margin-bottom: 8px;
}

.dialog-message {
  font-size: 13px;
  color: var(--on-surface-variant);
  line-height: 1.5;
  margin-bottom: 20px;
  word-break: break-word;
}

.dialog-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
}

.dialog-btn {
  padding: 8px 16px;
  font-size: 12px;
  min-width: 74px;
  border-radius: 10px;
}

.clip-sniffer-banner {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px 8px;
  background: var(--surface-container-high);
  border: 1px solid var(--primary);
  border-radius: 10px;
  padding: 6px 10px;
  margin-top: 8px;
  animation: banner-slide-down 0.22s cubic-bezier(0.16, 1, 0.3, 1);
  will-change: transform, opacity;
}

@keyframes banner-slide-down {
  from {
    opacity: 0;
    transform: translateY(-4px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

.task-card-active {
  animation: task-appear 0.24s cubic-bezier(0.16, 1, 0.3, 1);
  will-change: transform, opacity;
}

@keyframes task-appear {
  from {
    opacity: 0;
    transform: translateY(-6px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

.clip-sniffer-icon {
  color: var(--primary);
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.clip-sniffer-content {
  flex: 1 1 120px;
  min-width: 0;
}

.clip-sniffer-title {
  font-size: 10px;
  font-weight: 600;
  color: var(--primary);
  line-height: 1.2;
}

.clip-sniffer-url {
  font-size: 10px;
  color: var(--on-surface);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  font-family: inherit;
  margin-top: 1px;
  line-height: 1.3;
}

.clip-sniffer-actions {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-shrink: 0;
  margin-left: auto;
}

.clip-action-btn {
  padding: 3px 7px;
  font-size: 10px;
  border-radius: 7px;
  gap: 3px;
}

.clip-dismiss-btn {
  width: 22px;
  height: 22px;
  background: transparent;
  border: none;
  color: var(--on-surface-variant);
  display: flex;
  align-items: center;
  justify-content: center;
}

.storage-card {
  background: var(--surface-container-low);
  border: 1px solid var(--surface-container-high);
  border-radius: 14px;
  padding: 12px 14px;
  margin-top: 16px;
}

.storage-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.junk-clean-btn {
  padding: 5px 10px;
  font-size: 11px;
  border-radius: 8px;
  display: flex;
  align-items: center;
  gap: 5px;
}

.junk-clean-btn.active {
  background: rgba(229, 153, 149, 0.15);
  color: var(--error);
  border-color: rgba(229, 153, 149, 0.4);
}

.storage-bar-track {
  width: 100%;
  height: 4px;
  background: var(--surface-container-high);
  border-radius: 2px;
  margin-top: 10px;
  overflow: hidden;
}

.storage-bar-fill.media {
  height: 100%;
  background: var(--primary);
  border-radius: 2px;
  transition: width 0.3s ease;
}

.recent-controls-card {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-bottom: 10px;
}

.search-input-box {
  display: flex;
  align-items: center;
  gap: 8px;
  background: var(--surface-container-low);
  border: 1px solid var(--surface-container-high);
  border-radius: 12px;
  padding: 6px 12px;
  overflow: hidden;
}

.search-input {
  flex: 1;
  min-width: 0;
  width: 100%;
  background: transparent;
  border: none;
  color: var(--on-surface);
  font-size: 12px;
  outline: none;
}

.btn-search-clear {
  background: transparent;
  border: none;
  color: var(--on-surface-variant);
  font-size: 12px;
  cursor: pointer;
  padding: 0 4px;
}

.filter-chips-row {
  display: flex;
  gap: 6px;
  overflow-x: auto;
  padding-bottom: 2px;
  scrollbar-width: none;
}

.filter-chips-row::-webkit-scrollbar {
  display: none;
}

.filter-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 5px 10px;
  border-radius: 20px;
  background: var(--surface-container-low);
  border: 1px solid var(--surface-container-high);
  color: var(--on-surface-variant);
  font-size: 11px;
  white-space: nowrap;
  cursor: pointer;
  transition: transform 0.12s cubic-bezier(0.2, 0, 0, 1), background-color 0.15s ease, border-color 0.15s ease;
  will-change: transform;
}

.filter-chip:active {
  transform: scale(0.95);
}

.filter-chip.active {
  background: var(--primary);
  color: var(--on-primary);
  border-color: var(--primary);
  font-weight: 600;
}

.preview-backdrop {
  position: fixed;
  top: 0;
  left: 0;
  width: 100vw;
  height: 100vh;
  background: rgba(14, 14, 14, 0.94);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 9998;
  padding: 16px;
  touch-action: none;
}

.preview-card {
  background: var(--surface-container-high);
  border: 1px solid var(--outline-variant);
  border-radius: 20px;
  width: 100%;
  max-width: 480px;
  max-height: 90vh;
  display: flex;
  flex-direction: column;
  box-shadow: 0 20px 40px rgba(0, 0, 0, 0.7);
  animation: dialog-pop 0.15s cubic-bezier(0.2, 0, 0, 1);
  overflow: hidden;
}

.preview-top-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 16px;
  border-bottom: 1px solid var(--surface-container-low);
}

.preview-title-box {
  min-width: 0;
  flex: 1;
}

.preview-filename {
  font-size: 13px;
  font-weight: 600;
  color: var(--on-surface);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.preview-meta {
  font-size: 11px;
  color: var(--on-surface-variant);
  font-family: inherit;
  font-variant-numeric: tabular-nums;
  margin-top: 2px;
}

.preview-close-btn {
  width: 32px;
  height: 32px;
  background: transparent;
  border: none;
  color: var(--on-surface-variant);
}

.preview-body {
  flex: 1;
  min-height: 220px;
  max-height: calc(90vh - 120px);
  display: flex;
  align-items: center;
  justify-content: center;
  background: #000;
  position: relative;
  overflow: hidden;
}

.preview-center-box {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 24px;
  text-align: center;
}

.preview-image-container {
  width: 100%;
  height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  position: relative;
}

.preview-image {
  max-width: 100%;
  max-height: 60vh;
  object-fit: contain;
  display: block;
}

.preview-nav-btn {
  position: absolute;
  top: 50%;
  transform: translateY(-50%);
  width: 40px;
  height: 40px;
  border-radius: 20px;
  background: rgba(0, 0, 0, 0.6);
  border: 1px solid rgba(255, 255, 255, 0.2);
  color: #fff;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
}

.preview-nav-btn.prev {
  left: 8px;
}

.preview-nav-btn.next {
  right: 8px;
}

.preview-nav-btn:disabled {
  opacity: 0.3;
  cursor: not-allowed;
}

.preview-bottom-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 16px;
  border-top: 1px solid var(--surface-container-low);
  background: var(--surface-container-high);
}

.cookie-health-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(130px, 1fr));
  gap: 8px;
}

.cookie-health-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 10px;
  border-radius: 10px;
  background: var(--surface-container-low);
  border: 1px solid var(--surface-container-high);
  transition: background-color 0.2s ease, border-color 0.2s ease;
}

.cookie-health-item.active {
  border-color: rgba(99, 219, 142, 0.35);
  background: rgba(99, 219, 142, 0.08);
}

.cookie-health-icon {
  color: var(--on-surface-variant);
  display: flex;
  align-items: center;
  flex-shrink: 0;
}

.cookie-health-item.active .cookie-health-icon {
  color: var(--primary);
}

.cookie-health-info {
  min-width: 0;
  flex: 1;
}

.cookie-health-name {
  font-size: 11px;
  font-weight: 600;
  color: var(--on-surface);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.cookie-health-desc {
  font-size: 9px;
  color: var(--on-surface-variant);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  margin-top: 1px;
}

.cookie-status-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--outline-variant);
  flex-shrink: 0;
}

.cookie-status-dot.active {
  background: #63db8e;
}
</style>
