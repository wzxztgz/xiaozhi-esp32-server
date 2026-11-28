<template>
  <div class="welcome">
    <HeaderBar />
    <div class="main-wrapper">
      <div class="content-panel">
        <div class="content-area">
          <el-card class="user-card" shadow="never">
            <div class="operation-header">
              <h2 class="page-title">{{ $t('serverLog.pageTitle') }}</h2>
              <div class="right-operations">
                <el-date-picker v-model="dateRange" type="datetimerange" value-format="yyyy-MM-dd HH:mm"
                  format="yyyy-MM-dd HH:mm" range-separator="-"
                  :start-placeholder="$t('serverLog.startTime')" :end-placeholder="$t('serverLog.endTime')"
                  :clearable="false" />
                <el-input :placeholder="$t('serverLog.keywordPlaceholder')" v-model="keyword" class="search-input"
                  clearable @keyup.enter.native="handleSearch" />
                <el-input :placeholder="$t('serverLog.deviceIdPlaceholder')" v-model.trim="deviceId"
                  class="search-input" clearable @clear="handleSearch" @keyup.enter.native="handleSearch" />
                <el-switch v-model="descending" class="order-switch" :disabled="realtime"
                  :active-text="$t('serverLog.newestFirst')" :inactive-text="$t('serverLog.oldestFirst')"
                  @change="handleOrderChange" />
                <el-switch v-model="realtime" class="order-switch" :active-text="$t('serverLog.realtime')"
                  @change="handleRealtimeChange" />
                <CustomButton icon="el-icon-search" type="confirm" @click="handleSearch">{{ $t('serverLog.search') }}
                </CustomButton>
              </div>
            </div>
            <el-alert v-if="truncated && !realtime" class="truncate-alert" type="warning" :closable="false" show-icon
              :title="$t(descending ? 'serverLog.truncated' : 'serverLog.truncatedOldest')" />
            <div class="log-view">
              <div class="log-list" ref="logList" v-loading="loading" @scroll="onLogScroll">
                <div v-if="realtime && loadingOlder" class="log-more">{{ $t('serverLog.loadingOlder') }}</div>
                <div v-if="!loading && displayLines.length === 0" class="log-empty">{{ $t('serverLog.empty') }}</div>
                <pre v-for="(line, index) in displayLines" :key="lineKey(index)" class="log-line">{{ line }}</pre>
              </div>
              <button v-if="realtime && !following && buffer.length" type="button" class="jump-latest"
                @click="jumpToLatest">{{ $t('serverLog.backToLatest') }}</button>
            </div>
            <div class="pager" v-show="!realtime">
              <el-pagination background layout="total, sizes, prev, pager, next" :current-page="currentPage"
                :page-size="pageSize" :page-sizes="pageSizeOptions" :total="total" @size-change="handlePageSizeChange"
                @current-change="goToPage" />
            </div>
          </el-card>
        </div>
      </div>
    </div>
    <el-footer>
      <version-footer />
    </el-footer>
  </div>
</template>

<script>
import Api from "@/apis/api";
import HeaderBar from "@/components/HeaderBar.vue";
import VersionFooter from "@/components/VersionFooter.vue";
import CustomButton from "@/components/CustomButton.vue";

const LIVE_WINDOW = 400;
const LIVE_MEMORY = 5000;
const LIVE_INTERVAL_MS = 3000;
const LIVE_PAGE = 200;

export default {
  components: { HeaderBar, VersionFooter, CustomButton },
  data() {
    const now = new Date();
    const pad = (n) => String(n).padStart(2, "0");
    const dayStart = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())} 00:00`;
    const minuteNow = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())} ${pad(now.getHours())}:${pad(now.getMinutes())}`;
    return {
      dateRange: [dayStart, minuteNow],
      keyword: "",
      deviceId: "",
      appliedDeviceId: "",
      descending: true,
      realtime: false,
      lines: [],
      buffer: [],
      windowStart: 0,
      following: true,
      loadingOlder: false,
      noMoreOlder: false,
      tailDropped: false,
      currentPage: 1,
      pageSize: 100,
      pageSizeOptions: [50, 100, 200],
      total: 0,
      truncated: false,
      loading: false,
      liveTimer: null,
      liveEpoch: 0,
      liveRequesting: false,
      liveCatchup: 0,
      adjustingScroll: false,
      lastLiveError: "",
    };
  },
  computed: {
    displayLines() {
      if (!this.realtime) {
        return this.lines;
      }
      return this.buffer.slice(this.windowStart, this.windowStart + LIVE_WINDOW);
    },
  },
  created() {
    this.fetchLogs();
  },
  beforeDestroy() {
    this.stopLive();
  },
  methods: {
    lineKey(index) {
      return this.realtime ? `${this.windowStart}-${index}` : String(index);
    },
    lineTime(line) {
      const matched = /^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}(?:\.\d+)?)/.exec(line || "");
      return matched ? matched[1] : "";
    },
    liveEnd() {
      const now = new Date();
      const pad = (n) => String(n).padStart(2, "0");
      const minuteNow = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())} ${pad(now.getHours())}:${pad(now.getMinutes())}`;
      const selected = this.dateRange && this.dateRange[1];
      return selected && selected > minuteNow ? selected : minuteNow;
    },
    handleSearch() {
      this.appliedDeviceId = this.deviceId;
      this.currentPage = 1;
      if (this.realtime) {
        this.startLive();
        return;
      }
      this.fetchLogs();
    },
    handleOrderChange() {
      if (this.realtime) {
        return;
      }
      this.currentPage = 1;
      this.fetchLogs();
    },
    handleRealtimeChange() {
      if (this.realtime) {
        this.startLive();
        return;
      }
      this.stopLive();
      this.buffer = [];
      this.windowStart = 0;
      this.following = true;
      this.fetchLogs();
    },
    handlePageSizeChange(val) {
      this.pageSize = val;
      this.currentPage = 1;
      this.fetchLogs();
    },
    goToPage(page) {
      this.currentPage = page;
      this.fetchLogs();
    },
    requestLogs(params, onOk, onFail) {
      Api.admin.getServerLog(
        { ...params, deviceId: this.appliedDeviceId },
        ({ data }) => {
          if (data.code === 0) {
            onOk(data.data || {});
            return;
          }
          onFail(data.msg);
        },
        (res) => {
          const msg = res && res.data && res.data.msg;
          onFail(msg);
        }
      );
    },
    fetchLogs() {
      if (this.realtime) {
        this.startLive();
        return;
      }
      if (!this.dateRange || this.dateRange.length !== 2) {
        this.$message.warning(this.$t("serverLog.pickDate"));
        return;
      }
      this.loading = true;
      this.requestLogs(
        {
          startDate: this.dateRange[0],
          endDate: this.dateRange[1],
          keyword: this.keyword,
          page: this.currentPage,
          limit: this.pageSize,
          order: this.descending ? "desc" : "asc",
        },
        (pageData) => {
          this.loading = false;
          this.lines = pageData.list || [];
          this.total = pageData.total || 0;
          this.truncated = !!pageData.truncated;
        },
        (msg) => {
          this.loading = false;
          this.lines = [];
          this.total = 0;
          this.truncated = false;
          if (msg) {
            this.$message.error(msg);
          }
        }
      );
    },
    startLive() {
      this.stopLive();
      if (!this.dateRange || this.dateRange.length !== 2) {
        this.realtime = false;
        this.$message.warning(this.$t("serverLog.pickDate"));
        return;
      }
      this.buffer = [];
      this.lines = [];
      this.windowStart = 0;
      this.following = true;
      this.noMoreOlder = false;
      this.tailDropped = false;
      this.loadingOlder = false;
      this.loading = true;
      this.liveCatchup = 0;
      this.pollLive(true);
      this.liveTimer = setInterval(() => {
        this.liveCatchup = 0;
        this.pollLive(false);
      }, LIVE_INTERVAL_MS);
    },
    stopLive() {
      this.liveEpoch += 1;
      this.liveRequesting = false;
      this.loadingOlder = false;
      if (this.liveTimer) {
        clearInterval(this.liveTimer);
        this.liveTimer = null;
      }
    },
    pollLive(reset) {
      if (!this.realtime || this.liveRequesting) {
        return;
      }
      const epoch = this.liveEpoch;
      const after = !reset && this.buffer.length ? this.lineTime(this.buffer[this.buffer.length - 1]) : "";
      this.liveRequesting = true;
      this.requestLogs(
        {
          startDate: this.dateRange[0],
          endDate: this.liveEnd(),
          keyword: this.keyword,
          page: 1,
          limit: LIVE_PAGE,
          order: after ? "asc" : "desc",
          after: after || undefined,
        },
        (pageData) => {
          if (epoch !== this.liveEpoch) {
            return;
          }
          this.liveRequesting = false;
          this.loading = false;
          this.lastLiveError = "";
          const list = pageData.list || [];
          if (!after) {
            this.buffer = list.slice().reverse();
            this.truncated = !!pageData.truncated;
            this.noMoreOlder = false;
            this.tailDropped = false;
            this.following = true;
            this.trimMemory();
            this.pinToTail();
            return;
          }
          if (!list.length) {
            return;
          }
          this.appendLive(list);
          if (list.length >= LIVE_PAGE && this.liveCatchup < 4) {
            this.liveCatchup += 1;
            this.pollLive(false);
          }
        },
        (msg) => {
          if (epoch !== this.liveEpoch) {
            return;
          }
          this.liveRequesting = false;
          this.loading = false;
          if (msg && msg !== this.lastLiveError) {
            this.lastLiveError = msg;
            this.$message.error(msg);
          }
        }
      );
    },
    appendLive(chronoLines) {
      const el = this.$refs.logList;
      const distanceFromBottom = el ? el.scrollHeight - el.scrollTop - el.clientHeight : 0;
      this.buffer.push(...chronoLines);
      this.trimMemory();
      if (this.following) {
        this.pinToTail();
        return;
      }
      this.$nextTick(() => {
        const box = this.$refs.logList;
        if (!box) {
          return;
        }
        box.scrollTop = Math.max(0, box.scrollHeight - box.clientHeight - distanceFromBottom);
      });
    },
    trimMemory() {
      const extra = this.buffer.length - LIVE_MEMORY;
      if (extra <= 0) {
        if (this.following) {
          this.windowStart = Math.max(0, this.buffer.length - LIVE_WINDOW);
        }
        return;
      }
      if (this.following) {
        this.buffer.splice(0, extra);
        this.windowStart = Math.max(0, this.buffer.length - LIVE_WINDOW);
        return;
      }
      const drop = Math.min(extra, this.windowStart);
      if (drop > 0) {
        this.buffer.splice(0, drop);
        this.windowStart -= drop;
      }
      const overflow = this.buffer.length - LIVE_MEMORY;
      const viewEnd = this.windowStart + LIVE_WINDOW;
      if (overflow > 0 && this.buffer.length - viewEnd > 0) {
        const tailDrop = Math.min(overflow, this.buffer.length - viewEnd);
        this.buffer.splice(this.buffer.length - tailDrop, tailDrop);
        this.tailDropped = true;
      }
    },
    pinToTail() {
      this.windowStart = Math.max(0, this.buffer.length - LIVE_WINDOW);
      this.adjustingScroll = true;
      this.$nextTick(() => {
        const el = this.$refs.logList;
        if (el) {
          el.scrollTop = el.scrollHeight;
        }
        this.$nextTick(() => {
          this.adjustingScroll = false;
        });
      });
    },
    jumpToLatest() {
      this.following = true;
      if (this.tailDropped) {
        this.startLive();
        return;
      }
      this.pinToTail();
    },
    onLogScroll() {
      if (!this.realtime || this.adjustingScroll || this.loadingOlder) {
        return;
      }
      const el = this.$refs.logList;
      if (!el) {
        return;
      }
      const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
      const showsTail = this.windowStart + LIVE_WINDOW >= this.buffer.length;
      this.following = distanceFromBottom < 48 && showsTail;
      if (el.scrollTop < 32 && !this.following) {
        this.revealOlder();
      } else if (distanceFromBottom < 32 && !showsTail) {
        this.revealNewer();
      }
    },
    revealOlder() {
      if (this.windowStart > 0) {
        const step = Math.min(120, this.windowStart);
        this.adjustingScroll = true;
        this.windowStart -= step;
        this.$nextTick(() => {
          const el = this.$refs.logList;
          if (el) {
            el.scrollTop = 40;
          }
          this.$nextTick(() => {
            this.adjustingScroll = false;
          });
        });
        return;
      }
      this.fetchOlder();
    },
    revealNewer() {
      const hiddenBelow = this.buffer.length - (this.windowStart + LIVE_WINDOW);
      if (hiddenBelow <= 0) {
        return;
      }
      const step = Math.min(120, hiddenBelow);
      this.adjustingScroll = true;
      this.windowStart += step;
      this.$nextTick(() => {
        const el = this.$refs.logList;
        if (!el) {
          this.adjustingScroll = false;
          return;
        }
        const atEnd = this.windowStart + LIVE_WINDOW >= this.buffer.length;
        if (atEnd) {
          el.scrollTop = el.scrollHeight;
          this.following = true;
        } else {
          el.scrollTop = Math.max(40, el.scrollHeight - el.clientHeight - 80);
        }
        this.$nextTick(() => {
          this.adjustingScroll = false;
        });
      });
    },
    fetchOlder(page = 1, collected = []) {
      if (!this.realtime || this.noMoreOlder || !this.buffer.length || (this.loadingOlder && page === 1)) {
        return;
      }
      const cursor = this.lineTime(this.buffer[0]);
      if (!cursor) {
        this.noMoreOlder = true;
        return;
      }
      const epoch = this.liveEpoch;
      this.loadingOlder = true;
      this.requestLogs(
        {
          startDate: this.dateRange[0],
          endDate: this.liveEnd(),
          keyword: this.keyword,
          page,
          limit: LIVE_PAGE,
          order: "desc",
          before: cursor,
        },
        (pageData) => {
          if (epoch !== this.liveEpoch || !this.realtime) {
            return;
          }
          const list = pageData.list || [];
          const head = new Set();
          for (const line of this.buffer) {
            if (this.lineTime(line) !== cursor) {
              break;
            }
            head.add(line);
          }
          list.forEach((line) => {
            const time = this.lineTime(line);
            if (!time || time > cursor) {
              return;
            }
            if (time === cursor && head.has(line)) {
              return;
            }
            collected.push(line);
          });
          if (collected.length < 50 && list.length >= LIVE_PAGE && page < 10) {
            this.fetchOlder(page + 1, collected);
            return;
          }
          this.loadingOlder = false;
          if (!collected.length) {
            this.noMoreOlder = true;
            return;
          }
          const added = collected.slice().reverse();
          this.buffer = added.concat(this.buffer);
          this.windowStart = 0;
          this.adjustingScroll = true;
          this.$nextTick(() => {
            const el = this.$refs.logList;
            const nodes = el ? el.querySelectorAll(".log-line") : [];
            const junction = nodes[Math.min(added.length, nodes.length - 1)];
            if (el && junction) {
              el.scrollTop = Math.max(40, junction.offsetTop - 24);
            } else if (el) {
              el.scrollTop = 40;
            }
            this.$nextTick(() => {
              this.adjustingScroll = false;
            });
          });
        },
        (msg) => {
          if (epoch !== this.liveEpoch) {
            return;
          }
          this.loadingOlder = false;
          if (msg) {
            this.$message.error(msg);
          }
        }
      );
    },
  },
};
</script>

<style lang="scss" scoped>
.welcome {
  min-width: 900px;
  min-height: 506px;
  height: 100vh;
  display: flex;
  position: relative;
  flex-direction: column;
  background: #eff4ff;
  overflow: hidden;
}

.main-wrapper {
  height: calc(100vh - 63px - 35px);
  padding: 20px 22px 0;
  display: flex;
  flex-direction: column;
  box-sizing: border-box;
}

.operation-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 0 0 16px 0;
}

.page-title {
  font-weight: 500;
  font-size: 24px;
  margin: 0;
  white-space: nowrap;
}

.right-operations {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-left: auto;
  align-items: center;
}

.search-input {
  width: 220px;
}

.order-switch {
  flex-shrink: 0;
}

.truncate-alert {
  margin-bottom: 12px;
  text-align: left;
}

.log-view {
  position: relative;
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.log-list {
  flex: 1;
  min-height: 0;
  overflow: auto;
  background: #1e1e1e;
  border-radius: 8px;
  padding: 12px;
  text-align: left;
}

.log-more {
  color: #9aa0a6;
  font-size: 12px;
  text-align: center;
  padding-bottom: 8px;
}

.jump-latest {
  position: absolute;
  right: 28px;
  bottom: 16px;
  z-index: 2;
  border: none;
  border-radius: 14px;
  padding: 6px 12px;
  background: #5778ff;
  color: #fff;
  cursor: pointer;
  font-size: 12px;
}

.log-empty {
  color: #c0c4cc;
  text-align: center;
  padding: 40px 0;
}

.log-line {
  margin: 0;
  font-family: Menlo, Consolas, monospace;
  font-size: 12px;
  line-height: 1.6;
  color: #e8e8e8;
  white-space: pre-wrap;
  word-break: break-all;
}

.pager {
  display: flex;
  justify-content: flex-end;
  padding-top: 12px;
}

.content-panel {
  display: flex;
  overflow: hidden;
  height: 100%;
  border-radius: 15px;
  background: transparent;
  border: 1px solid #fff;
}

.content-area {
  flex: 1;
  height: 100%;
  min-width: 600px;
  overflow: hidden;
  background-color: white;
  display: flex;
  flex-direction: column;
}

.user-card {
  background: white;
  flex: 1;
  display: flex;
  flex-direction: column;
  border: none;
  box-shadow: none;
  overflow: hidden;

  ::v-deep .el-card__body {
    padding: 14px 20px;
    display: flex;
    flex-direction: column;
    flex: 1;
    overflow: hidden;
  }
}
</style>
