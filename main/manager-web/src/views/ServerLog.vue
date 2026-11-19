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
                <CustomButton icon="el-icon-search" type="confirm" @click="handleSearch">{{ $t('serverLog.search') }}
                </CustomButton>
              </div>
            </div>
            <el-alert v-if="truncated" class="truncate-alert" type="warning" :closable="false" show-icon
              :title="$t('serverLog.truncated')" />
            <div class="log-list" v-loading="loading">
              <div v-if="!loading && lines.length === 0" class="log-empty">{{ $t('serverLog.empty') }}</div>
              <pre v-for="(line, index) in lines" :key="index" class="log-line">{{ line }}</pre>
            </div>
            <div class="pager">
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
      lines: [],
      currentPage: 1,
      pageSize: 100,
      pageSizeOptions: [50, 100, 200],
      total: 0,
      truncated: false,
      loading: false,
    };
  },
  created() {
    this.fetchLogs();
  },
  methods: {
    handleSearch() {
      this.currentPage = 1;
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
    fetchLogs() {
      if (!this.dateRange || this.dateRange.length !== 2) {
        this.$message.warning(this.$t("serverLog.pickDate"));
        return;
      }
      this.loading = true;
      Api.admin.getServerLog(
        {
          startDate: this.dateRange[0],
          endDate: this.dateRange[1],
          keyword: this.keyword,
          page: this.currentPage,
          limit: this.pageSize,
        },
        ({ data }) => {
          this.loading = false;
          if (data.code === 0) {
            this.lines = data.data.list || [];
            this.total = data.data.total || 0;
            this.truncated = !!data.data.truncated;
          }
        },
        (res) => {
          this.loading = false;
          this.lines = [];
          this.total = 0;
          this.truncated = false;
          const msg = res && res.data && res.data.msg;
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
  gap: 10px;
  margin-left: auto;
  align-items: center;
}

.search-input {
  width: 220px;
}

.truncate-alert {
  margin-bottom: 12px;
  text-align: left;
}

.log-list {
  flex: 1;
  overflow: auto;
  background: #1e1e1e;
  border-radius: 8px;
  padding: 12px;
  text-align: left;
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
