<template>
  <div class="welcome">
    <!-- 公共头部 -->
    <HeaderBar :devices="devices" />
    <el-main style="padding: 20px;display: flex;flex-direction: column;">
      <div>
        <!-- 首页内容 -->
        <div class="add-device">
          <div class="add-device-bg">
            <div class="hellow-text" style="padding-top: 30px;">
              {{ $t('home.greeting') }}
            </div>
            <div class="hellow-text">
              {{ $t('home.wish') }}
            </div>
            <div class="hi-hint">
              let's have a wonderful day!
            </div>
            <div class="add-device-options">
            <div class="search-container">
              <div class="search-wrapper">
                  <el-input
                    v-model="search"
                    :placeholder="$t('header.searchPlaceholder')"
                    class="custom-search-input"
                    @keyup.enter.native="handleSearch"
                    @clear="handleSearchReset"
                    clearable
                    ref="searchInput"
                    @focus="showSearchHistory"
                    @blur="hideSearchHistory"
                  >
                    <i slot="suffix" class="el-icon-search search-icon" @click="handleSearch"></i>
                  </el-input>
                  <!-- 搜索历史下拉框 -->
                  <div v-if="showHistory && searchHistory.length > 0" class="search-history-dropdown">
                    <div class="search-history-header">
                      <span>{{ $t("header.searchHistory") }}</span>
                      <el-button type="text" size="small" class="clear-history-btn" @click="clearSearchHistory">
                        {{ $t("header.clearHistory") }}
                      </el-button>
                    </div>
                    <div class="search-history-list">
                      <div v-for="(item, index) in searchHistory" :key="index" class="search-history-item"
                        @click.stop="selectSearchHistory(item)">
                        <span class="history-text">{{ item }}</span>
                        <i class="el-icon-close clear-item-icon" @click.stop="removeSearchHistory(index)"></i>
                      </div>
                    </div>
                  </div>
                </div>
              </div>
              <div v-if="isSuperAdmin" class="account-filter-container">
                <el-select
                  v-model="selectedAccountFilter"
                  class="account-filter-select"
                  filterable
                  remote
                  :remote-method="searchAccountOptions"
                  :loading="accountSearchLoading"
                  :placeholder="$t('home.accountFilterPlaceholder')"
                  @change="handleAccountFilterChange"
                  @visible-change="handleAccountDropdownVisible"
                >
                  <el-option value="__ALL__" :label="$t('home.allAccounts')" />
                  <el-option value="__MINE__" :label="$t('home.myAccount')" />
                  <el-option
                    v-for="item in accountOptions"
                    :key="item.userid"
                    :value="String(item.userid)"
                    :label="formatAccountOptionLabel(item)"
                  />
                </el-select>
              </div>
              <el-button
                v-if="isSuperAdmin"
                icon="el-icon-delete"
                class="cleanup-empty-agent-btn"
                :loading="isCleaningEmptyAgents"
                @click="confirmCleanupEmptyAgents"
              >{{ $t('home.cleanupEmptyAgents') }}</el-button>
              <el-button icon="el-icon-plus" class="add-device-btn" @click="showAddDialog">{{ $t('home.addAgent') }}</el-button>
            </div>
          </div>
        </div>
        <div v-if="isSuperAdmin && isFilteredByAccount" class="account-filter-banner">
          <span>{{ $t('home.currentFilteredAccount') }}：<strong>{{ activeFilteredAccountLabel }}</strong></span>
          <el-button type="text" size="mini" class="clear-account-filter-btn" @click="resetAccountFilter">
            {{ $t('home.viewAllAccounts') }}
          </el-button>
        </div>
        <div class="device-list-container">
          <template v-if="isLoading">
            <div v-for="i in skeletonCount" :key="'skeleton-' + i" class="skeleton-item">
              <div class="skeleton-image"></div>
              <div class="skeleton-content">
                <div class="skeleton-line"></div>
                <div class="skeleton-line-short"></div>
              </div>
            </div>
          </template>

          <template v-else-if="devices.length > 0">
            <DeviceItem v-for="item in devices" :key="item.agentId || item.id" :device="item" :feature-status="featureStatus" 
              @configure="goToRoleConfig" @deviceManage="handleDeviceManage" @delete="handleDeleteAgent" 
              @chat-history="handleShowChatHistory" />
          </template>

          <div v-else class="device-list-empty">
            <el-empty :description="$t('home.noAgents')" />
          </div>
        </div>
        <CustomPagination
          v-if="!isLoading && total > 0"
          class="home-pagination"
          :total="total"
          :current-page="currentPage"
          :page-size="pageSize"
          :page-size-options="pageSizeOptions"
          @page-change="handlePageChange"
          @size-change="handleSizeChange"
        />
      </div>
      <AddWisdomBodyDialog :visible.sync="addDeviceDialogVisible" @confirm="handleWisdomBodyAdded" />
      <el-dialog
        :visible.sync="deleteAgentDialogVisible"
        :close-on-click-modal="!isDeletingAgent"
        :close-on-press-escape="!isDeletingAgent"
        :show-close="!isDeletingAgent"
        width="520px"
        append-to-body
        class="delete-agent-dialog"
        @closed="resetDeleteAgentDialog"
      >
        <template slot="title">
          <div class="delete-agent-title">
            <img src="@/assets/knowledge-base/level.png" class="delete-agent-title-icon" />
            <span>{{ $t('home.deleteConfirmTitle') }}</span>
          </div>
        </template>
        <div class="delete-agent-content">
          <i class="el-icon-warning-outline delete-agent-warning"></i>
          <div class="delete-agent-message">
            <div class="delete-agent-copy-guard" @copy.prevent @cut.prevent @contextmenu.prevent>
              {{ $t('home.confirmDeleteAgent', { agentName: deleteTargetAgentName }) }}
            </div>
            <div class="delete-agent-target delete-agent-copy-guard" @copy.prevent @cut.prevent @contextmenu.prevent>
              {{ deleteTargetAgentName }}
            </div>
            <el-input
              ref="deleteAgentConfirmInput"
              v-model="deleteAgentConfirmText"
              class="delete-agent-input"
              :placeholder="$t('home.deleteAgentNamePlaceholder')"
              clearable
              @paste.native.prevent="handleDeleteAgentPaste"
              @drop.native.prevent="handleDeleteAgentPaste"
              @contextmenu.native.prevent
              @keyup.enter.native="confirmDeleteAgent"
            />
            <div v-if="deleteAgentConfirmText && !isDeleteAgentNameMatched" class="delete-agent-helper">
              {{ $t('home.deleteAgentNameMismatch') }}
            </div>
          </div>
        </div>
        <span slot="footer" class="delete-agent-footer">
          <el-button class="delete-agent-cancel" :disabled="isDeletingAgent" @click="closeDeleteAgentDialog">{{ $t('button.cancel') }}</el-button>
          <el-button
            class="delete-agent-confirm"
            type="primary"
            :loading="isDeletingAgent"
            :disabled="!isDeleteAgentNameMatched"
            @click="confirmDeleteAgent"
          >
            {{ $t('button.ok') }}
          </el-button>
        </span>
      </el-dialog>
    </el-main>
    <el-footer>
      <version-footer />
    </el-footer>
    <chat-history-dialog :visible.sync="showChatHistory" :agent-id="currentAgentId" :agent-name="currentAgentName" />
  </div>

</template>

<script>
import Api from '@/apis/api';
import { mapState } from "vuex";
import AddWisdomBodyDialog from '@/components/AddWisdomBodyDialog.vue';
import ChatHistoryDialog from '@/components/ChatHistoryDialog.vue';
import CustomPagination from '@/components/CustomPagination.vue';
import DeviceItem from '@/components/DeviceItem.vue';
import HeaderBar from '@/components/HeaderBar.vue';
import VersionFooter from '@/components/VersionFooter.vue';
import featureManager from '@/utils/featureManager';

export default {
  name: 'HomePage',
  components: { DeviceItem, AddWisdomBodyDialog, HeaderBar, VersionFooter, ChatHistoryDialog, CustomPagination },
  data() {
    return {
      addDeviceDialogVisible: false,
      devices: [],
      isSearching: false,
      searchRegex: null,
      isLoading: true,
      skeletonCount: Number(localStorage.getItem('skeletonCount')) || 8,
      currentPage: 1,
      pageSize: 12,
      pageSizeOptions: [12, 24, 48, 96],
      total: 0,
      requestSeq: 0,
      showChatHistory: false,
      currentAgentId: '',
      currentAgentName: '',
      // 功能状态
      featureStatus: {
        voiceprintRecognition: false,
        voiceClone: false,
        knowledgeBase: false
      },
      search: "",
      showHistory: false,
      searchHistory: [],
      selectedAccountFilter: '__ALL__',
      selectedAccountLabel: '',
      accountOptions: [],
      accountSearchLoading: false,
      deleteAgentDialogVisible: false,
      deleteTargetAgentId: '',
      deleteTargetAgentName: '',
      deleteAgentConfirmText: '',
      isDeletingAgent: false,
      isCleaningEmptyAgents: false,
    }
  },

  computed: {
    ...mapState({
      userInfo: (state) => state.userInfo,
    }),
    isSuperAdmin() {
      return Boolean(this.userInfo && (this.userInfo.superAdmin || this.userInfo.roleType === 1));
    },
    activeFilterUserId() {
      if (!this.isSuperAdmin) {
        return null;
      }
      if (!this.selectedAccountFilter || this.selectedAccountFilter === '__ALL__') {
        return null;
      }
      if (this.selectedAccountFilter === '__MINE__') {
        return this.userInfo && this.userInfo.id ? String(this.userInfo.id) : null;
      }
      return String(this.selectedAccountFilter);
    },
    isFilteredByAccount() {
      return this.selectedAccountFilter && this.selectedAccountFilter !== '__ALL__';
    },
    activeFilteredAccountLabel() {
      if (this.selectedAccountFilter === '__MINE__') {
        return this.$t('home.myAccount');
      }
      if (this.selectedAccountLabel) {
        return this.selectedAccountLabel;
      }
      const matched = this.accountOptions.find(
        (item) => String(item.userid) === String(this.selectedAccountFilter)
      );
      return matched ? this.formatAccountOptionLabel(matched) : this.selectedAccountFilter;
    },
    isDeleteAgentNameMatched() {
      return !!this.deleteTargetAgentName && this.deleteAgentConfirmText === this.deleteTargetAgentName;
    },
  },

  watch: {
    '$route.query'(newQuery) {
      this.syncAccountFilterFromRoute(newQuery);
      this.currentPage = 1;
      this.fetchAgentList(1);
    },
  },

  async mounted() {
    this.syncAccountFilterFromRoute(this.$route.query);
    this.fetchAgentList(1);
    await this.loadFeatureStatus();
    // 从localStorage加载搜索历史
    this.loadSearchHistory();
  },

  methods: {
    // 加载功能状态
    async loadFeatureStatus() {
      await featureManager.waitForInitialization();
      const config = featureManager.getConfig();
      this.featureStatus = {
        voiceprintRecognition: config.voiceprintRecognition,
        voiceClone: config.voiceClone,
        knowledgeBase: config.knowledgeBase
      };
    },
    
    showAddDialog() {
      this.addDeviceDialogVisible = true
    },
    goToRoleConfig() {
      // 点击配置角色后跳转到角色配置页
      this.$router.push('/role-config')
    },
    handleWisdomBodyAdded(res) {
      this.currentPage = 1;
      this.fetchAgentList(1);
      this.addDeviceDialogVisible = false;
    },
    handleDeviceManage() {
      this.$router.push('/device-management');
    },
    handleSearchReset() {
      this.isSearching = false;
      this.currentPage = 1;
      this.fetchAgentList(1);
    },

    // 搜索更新智能体列表
    handleSearchResult(filteredList) {
      this.devices = filteredList; // 更新设备列表
    },
    // 分页获取智能体列表
    fetchAgentList(page = this.currentPage) {
      const targetPage = Math.max(1, Number(page) || 1);
      this.currentPage = targetPage;
      this.isLoading = true;
      const seq = ++this.requestSeq;

      const keyword = (this.search || '').trim();
      const params = {
        page: targetPage,
        limit: this.pageSize,
      };
      if (this.activeFilterUserId) {
        params.userId = this.activeFilterUserId;
      }
      if (keyword) {
        const isMac = /^([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$/.test(keyword);
        params.keyword = keyword;
        params.searchType = isMac ? 'mac' : 'name';
        this.isSearching = true;
      } else {
        this.isSearching = false;
      }

      Api.agent.getAgentPage(params, ({ data }) => {
        if (seq !== this.requestSeq) {
          return;
        }
        const pageData = data?.data;
        const list = Array.isArray(pageData?.list) ? pageData.list : [];
        const total = Number(pageData?.total) || 0;

        // 删除当前页最后一条记录后自动回退到上一页
        if (targetPage > 1 && list.length === 0 && total > 0) {
          const fallbackPage = Math.max(1, Math.ceil(total / this.pageSize));
          this.fetchAgentList(fallbackPage);
          return;
        }

        this.total = total;
        this.devices = list.map(item => ({
          ...item,
          agentId: item.id
        }));

        // 动态设置骨架屏数量（可选）
        this.skeletonCount = Math.min(
          Math.max(this.devices.length, 3),
          Math.min(this.pageSize, 12)
        );
        this.isLoading = false;
      }, (error) => {
        if (seq !== this.requestSeq) {
          return;
        }
        console.error('Failed to fetch agent list:', error);
        this.isLoading = false;
      });
    },
    handlePageChange(page) {
      this.fetchAgentList(page);
      this.scrollToListTop();
    },
    handleSizeChange(size) {
      this.pageSize = size;
      this.currentPage = 1;
      this.fetchAgentList(1);
      this.scrollToListTop();
    },
    scrollToListTop() {
      this.$nextTick(() => {
        const mainEl = this.$el && this.$el.querySelector('.el-main');
        if (mainEl && typeof mainEl.scrollTo === 'function') {
          mainEl.scrollTo({ top: 0, behavior: 'smooth' });
        } else if (typeof window !== 'undefined' && typeof window.scrollTo === 'function') {
          window.scrollTo({ top: 0, behavior: 'smooth' });
        }
      });
    },
    syncAccountFilterFromRoute(query) {
      if (!query || !query.userId) {
        this.selectedAccountFilter = '__ALL__';
        this.selectedAccountLabel = '';
        return;
      }
      const userId = String(query.userId);
      const username = query.username ? String(query.username) : userId;
      this.selectedAccountFilter = userId;
      this.selectedAccountLabel = username;
      const exists = this.accountOptions.some((item) => String(item.userid) === userId);
      if (!exists) {
        this.accountOptions = [
          { userid: userId, username, mobile: '' },
          ...this.accountOptions,
        ];
      }
    },
    formatAccountOptionLabel(item) {
      if (!item) return '';
      if (item.mobile && item.mobile !== item.username) {
        return `${item.username} (${item.mobile})`;
      }
      return item.username || String(item.userid);
    },
    handleAccountDropdownVisible(visible) {
      if (visible && this.accountOptions.length === 0) {
        this.searchAccountOptions('');
      }
    },
    searchAccountOptions(keyword) {
      if (!this.isSuperAdmin) return;
      this.accountSearchLoading = true;
      const trimmed = (keyword || '').trim();
      const params = { page: 1, limit: 20 };
      if (trimmed) {
        if (/^\+?\d+$/.test(trimmed)) {
          params.mobile = trimmed;
        } else {
          params.username = trimmed;
        }
      }
      Api.admin.getUserList(params, ({ data }) => {
        this.accountSearchLoading = false;
        if (data && data.code === 0 && data.data && Array.isArray(data.data.list)) {
          const list = data.data.list;
          if (this.selectedAccountFilter && this.selectedAccountFilter !== '__ALL__' && this.selectedAccountFilter !== '__MINE__') {
            const exists = list.some((item) => String(item.userid) === String(this.selectedAccountFilter));
            if (!exists && this.selectedAccountLabel) {
              list.unshift({
                userid: this.selectedAccountFilter,
                username: this.selectedAccountLabel,
                mobile: '',
              });
            }
          }
          this.accountOptions = list;
        }
      });
    },
    handleAccountFilterChange(val) {
      if (!val || val === '__ALL__') {
        this.resetAccountFilter();
        return;
      }
      if (val === '__MINE__') {
        this.selectedAccountLabel = this.$t('home.myAccount');
        if (this.$route.query && this.$route.query.userId) {
          this.$router.replace({ path: '/home', query: {} }).catch(() => {});
        }
      } else {
        const matched = this.accountOptions.find((item) => String(item.userid) === String(val));
        const label = matched ? this.formatAccountOptionLabel(matched) : String(val);
        this.selectedAccountLabel = label;
        const nextQuery = { userId: String(val), username: matched ? matched.username : label };
        if (String(this.$route.query?.userId || '') !== String(val)) {
          this.$router.replace({ path: '/home', query: nextQuery }).catch(() => {});
        }
      }
      this.currentPage = 1;
      this.fetchAgentList(1);
    },
    resetAccountFilter() {
      this.selectedAccountFilter = '__ALL__';
      this.selectedAccountLabel = '';
      if (this.$route.query && (this.$route.query.userId || this.$route.query.username)) {
        this.$router.replace({ path: '/home', query: {} }).catch(() => {});
      }
      this.currentPage = 1;
      this.fetchAgentList(1);
    },
    // 删除智能体
    handleDeleteAgent(device) {
      const targetAgent = typeof device === 'object'
        ? device
        : this.devices.find((item) => item.agentId === device || item.id === device);
      const agentId = targetAgent?.agentId || targetAgent?.id;
      const agentName = targetAgent?.agentName || '';

      if (!agentId || !agentName) {
        this.$message.error(this.$t('home.deleteAgentMissingInfo'));
        return;
      }

      this.deleteTargetAgentId = agentId;
      this.deleteTargetAgentName = agentName;
      this.deleteAgentConfirmText = '';
      this.deleteAgentDialogVisible = true;
      this.$nextTick(() => {
        if (this.$refs.deleteAgentConfirmInput) {
          this.$refs.deleteAgentConfirmInput.focus();
        }
      });
    },
    handleDeleteAgentPaste() {
      this.$message.warning(this.$t('home.deleteAgentPasteForbidden'));
    },
    closeDeleteAgentDialog() {
      if (this.isDeletingAgent) return;
      this.deleteAgentDialogVisible = false;
    },
    resetDeleteAgentDialog() {
      this.deleteTargetAgentId = '';
      this.deleteTargetAgentName = '';
      this.deleteAgentConfirmText = '';
      this.isDeletingAgent = false;
    },
    confirmCleanupEmptyAgents() {
      if (this.isCleaningEmptyAgents) return;
      const message = this.isFilteredByAccount
        ? this.$t('home.cleanupEmptyAgentsConfirmFiltered', { account: this.activeFilteredAccountLabel })
        : this.$t('home.cleanupEmptyAgentsConfirm');
      this.$confirm(message, this.$t('home.cleanupEmptyAgentsTitle'), {
        confirmButtonText: this.$t('button.ok'),
        cancelButtonText: this.$t('button.cancel'),
        type: 'warning',
      }).then(() => {
        this.cleanupEmptyAgents();
      }).catch(() => {});
    },
    cleanupEmptyAgents() {
      this.isCleaningEmptyAgents = true;
      Api.agent.cleanupAgentsWithoutDevices(this.activeFilterUserId, (res) => {
        this.isCleaningEmptyAgents = false;
        if (res.data.code === 0) {
          const count = Number(res.data.data) || 0;
          this.$message.success({
            message: this.$t('home.cleanupEmptyAgentsSuccess', { count }),
            showClose: true
          });
          this.fetchAgentList();
        } else {
          this.$message.error({
            message: res.data.msg || this.$t('home.cleanupEmptyAgentsFailed'),
            showClose: true
          });
        }
      }, (err) => {
        this.isCleaningEmptyAgents = false;
        const msg = err && err.data && err.data.msg;
        this.$message.error({
          message: msg || this.$t('home.cleanupEmptyAgentsFailed'),
          showClose: true
        });
      });
    },
    confirmDeleteAgent() {
      if (!this.isDeleteAgentNameMatched || this.isDeletingAgent) return;

      this.isDeletingAgent = true;
      Api.agent.deleteAgent(this.deleteTargetAgentId, (res) => {
        this.isDeletingAgent = false;
        if (res.data.code === 0) {
          this.$message.success({
            message: this.$t('home.deleteSuccess'),
            showClose: true
          });
          this.deleteAgentDialogVisible = false;
          this.fetchAgentList(); // 刷新列表
        } else {
          this.$message.error({
            message: res.data.msg || this.$t('home.deleteFailed'),
            showClose: true
          });
        }
      });
    },
    handleShowChatHistory({ agentId, agentName }) {
      this.currentAgentId = agentId;
      this.currentAgentName = agentName;
      this.showChatHistory = true;
    },
    // 处理搜索
    handleSearch() {
      const searchValue = this.search.trim();

      // 如果搜索内容为空，触发重置事件
      if (!searchValue) {
        this.handleSearchReset();
        return;
      }

      // 保存搜索历史
      this.saveSearchHistory(searchValue);

      // 搜索完成后让输入框失去焦点，从而触发blur事件隐藏搜索历史
      if (this.$refs.searchInput) {
        this.$refs.searchInput.blur();
      }

      this.currentPage = 1;
      this.fetchAgentList(1);
    },

    // 显示搜索历史
    showSearchHistory() {
      this.showHistory = true;
    },

    // 隐藏搜索历史
    hideSearchHistory() {
      // 延迟隐藏，以便点击事件能够执行
      setTimeout(() => {
        this.showHistory = false;
      }, 200);
    },

    // 加载搜索历史
    loadSearchHistory() {
      try {
        const history = localStorage.getItem(this.SEARCH_HISTORY_KEY);
        if (history) {
          this.searchHistory = JSON.parse(history);
        }
      } catch (error) {
        console.error("加载搜索历史失败:", error);
        this.searchHistory = [];
      }
    },

    // 保存搜索历史
    saveSearchHistory(keyword) {
      if (!keyword || this.searchHistory.includes(keyword)) {
        return;
      }

      // 添加到历史记录开头
      this.searchHistory.unshift(keyword);

      // 限制历史记录数量
      if (this.searchHistory.length > this.MAX_HISTORY_COUNT) {
        this.searchHistory = this.searchHistory.slice(0, this.MAX_HISTORY_COUNT);
      }

      // 保存到localStorage
      try {
        localStorage.setItem(this.SEARCH_HISTORY_KEY, JSON.stringify(this.searchHistory));
      } catch (error) {
        console.error("保存搜索历史失败:", error);
      }
    },

    // 选择搜索历史项
    selectSearchHistory(keyword) {
      this.search = keyword;
      this.handleSearch();
    },

    // 移除单个搜索历史项
    removeSearchHistory(index) {
      this.searchHistory.splice(index, 1);
      try {
        localStorage.setItem(this.SEARCH_HISTORY_KEY, JSON.stringify(this.searchHistory));
      } catch (error) {
        console.error("更新搜索历史失败:", error);
      }
    },

    // 清空所有搜索历史
    clearSearchHistory() {
      this.searchHistory = [];
      try {
        localStorage.removeItem(this.SEARCH_HISTORY_KEY);
      } catch (error) {
        console.error("清空搜索历史失败:", error);
      }
    },
  }
}
</script>

<style scoped>
.welcome {
  min-width: 900px;
  min-height: 506px;
  height: 100vh;
  display: flex;
  flex-direction: column;
  background: #eff4ff;
  background-size: cover;
  /* 确保背景图像覆盖整个元素 */
  background-position: center;
  /* 从顶部中心对齐 */
  -webkit-background-size: cover;
  /* 兼容老版本WebKit浏览器 */
  -o-background-size: cover;
  /* 兼容老版本Opera浏览器 */
}

.add-device {
  height: 195px;
  border-radius: 15px;
  position: relative;
  background: linear-gradient(269.62deg,
      #e0e6fd 0%,
      #cce7ff 49.69%,
      #d3d3fe 100%);
}

.add-device-bg {
  width: 100%;
  height: 100%;
  text-align: left;
  background-image: url("@/assets/home/main-top-bg.png");
  background-size: cover;
  /* 确保背景图像覆盖整个元素 */
  background-position: center;
  /* 从顶部中心对齐 */
  -webkit-background-size: cover;
  /* 兼容老版本WebKit浏览器 */
  -o-background-size: cover;
  box-sizing: border-box;

  /* 兼容老版本Opera浏览器 */
  .hellow-text {
    margin-left: 75px;
    color: #3d4566;
    font-size: 33px;
    font-weight: 700;
    letter-spacing: 0;
  }

  .hi-hint {
    font-weight: 400;
    font-size: 12px;
    text-align: left;
    color: #818cae;
    margin-left: 75px;
    margin-top: 5px;
  }
}
.add-device-options {
  display: flex;
  margin-top: 16px;
  margin-left: 75px;
  align-items: center;
}

.add-device-btn {
  color: #fff;
  margin-left: 10px;
  background: #3375fd;
  border-radius: 20px;
}

.cleanup-empty-agent-btn {
  margin-left: 10px;
  border-radius: 20px;
  color: #f56c6c;
  background: #fff;
  border-color: #fbc4c4;
}

.account-filter-container {
  margin-left: 10px;
  width: 220px;
}

.account-filter-select {
  width: 100%;
}

.account-filter-select::v-deep .el-input__inner {
  border-radius: 20px;
  border: 1px solid transparent;
  box-shadow: 0 2px 2px 0 #cfe1fb;
}

.account-filter-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: 14px;
  padding: 8px 16px;
  border-radius: 10px;
  background: #ffffff;
  color: #3d4566;
  font-size: 13px;
  box-shadow: 0 1px 4px rgba(61, 69, 102, 0.08);
}

.clear-account-filter-btn {
  padding: 0;
  font-size: 13px;
}

.search-container {
  width: 360px;
  margin-right: 5px;
}

.search-wrapper {
  position: relative;
}

.custom-search-input {
  &::v-deep .el-input__inner {
    border-radius: 20px;
    border: 1px solid transparent;
    box-shadow: 0 2px 2px 0 #cfe1fb;
  }
  &::v-deep .el-input__suffix {
    right: 10px;
  }
  &::v-deep .el-input__suffix-inner {
    display: flex;
    align-items: center;
    height: 100%;
    cursor: pointer;
  }
  .search-icon {
    font-size: 14px;
  }
}

.search-wrapper {
  position: relative;
}

.search-history-dropdown {
  position: absolute;
  top: 100%;
  left: 0;
  right: 0;
  background: white;
  border: 1px solid #e4e6ef;
  border-radius: 4px;
  box-shadow: 0 2px 12px 0 rgba(0, 0, 0, 0.1);
  z-index: 1000;
  margin-top: 2px;
}

.search-history-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 8px 12px;
  border-bottom: 1px solid #f0f0f0;
  font-size: 12px;
  color: #909399;
}

.clear-history-btn {
  color: #909399;
  font-size: 11px;
  padding: 0;
  height: auto;
}

.clear-history-btn:hover {
  color: #606266;
}

.search-history-list {
  max-height: 200px;
  overflow-y: auto;
}

.search-history-item {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 8px 12px;
  cursor: pointer;
  font-size: 12px;
  color: #606266;
}

.search-history-item:hover {
  background-color: #f5f7fa;
}

.search-wrapper {
  position: relative;
}

.search-history-dropdown {
  position: absolute;
  top: 100%;
  left: 0;
  right: 0;
  background: white;
  border: 1px solid #e4e6ef;
  border-radius: 10px;
  box-shadow: 0 2px 12px 0 rgba(0, 0, 0, 0.1);
  z-index: 1000;
  margin-top: 6px;
}

.clear-history-btn {
  color: #909399;
  font-size: 12px;
  padding: 0;
  height: auto;
}

.clear-history-btn:hover {
  color: #606266;
}

.search-history-list {
  max-height: 200px;
  overflow-y: auto;
}

.search-history-item {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 8px 12px;
  cursor: pointer;
  font-size: 12px;
  color: #606266;
}

.search-history-item:hover {
  background-color: #f5f7fa;
}

.search-history-item:hover .clear-item-icon {
  visibility: visible;
}

.clear-item-icon:hover {
  color: #ff4949;
}

.clear-item-icon {
  font-size: 10px;
  color: #909399;
  visibility: hidden;
}

.device-list-container {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(400px, 1fr));
  gap: 30px;
  padding: 30px 0;
}

.device-list-empty {
  grid-column: 1 / -1;
  padding: 20px 0;
}

.home-pagination {
  display: flex;
  justify-content: center;
  padding: 4px 0 24px;
}

/* 在 DeviceItem.vue 的样式中 */
.device-item {
  margin: 0 !important;
  /* 避免冲突 */
  width: auto !important;
}

.footer {
  font-size: 12px;
  font-weight: 400;
  margin-top: auto;
  padding-top: 30px;
  color: #979db1;
  text-align: center;
  /* 居中显示 */
}

/* 骨架屏动画 */
@keyframes shimmer {
  100% {
    transform: translateX(100%);
  }
}

.skeleton-item {
  background: #fff;
  border-radius: 8px;
  padding: 20px;
  height: 120px;
  position: relative;
  overflow: hidden;
  margin-bottom: 20px;
}

.skeleton-image {
  width: 80px;
  height: 80px;
  background: #f0f2f5;
  border-radius: 4px;
  float: left;
  position: relative;
  overflow: hidden;
}

.skeleton-content {
  margin-left: 100px;
}

.skeleton-line {
  height: 16px;
  background: #f0f2f5;
  border-radius: 4px;
  margin-bottom: 12px;
  width: 70%;
  position: relative;
  overflow: hidden;
}

.skeleton-line-short {
  height: 12px;
  background: #f0f2f5;
  border-radius: 4px;
  width: 50%;
}

.skeleton-item::after {
  content: '';
  position: absolute;
  top: 0;
  left: 0;
  width: 50%;
  height: 100%;
  background: linear-gradient(90deg,
      rgba(255, 255, 255, 0),
      rgba(255, 255, 255, 0.3),
      rgba(255, 255, 255, 0));
  animation: shimmer 1.5s infinite;
}

.delete-agent-content {
  display: flex;
  gap: 12px;
  align-items: flex-start;
}

.delete-agent-title {
  display: inline-flex;
  align-items: center;
  font-size: 18px;
  font-weight: 500;
  color: #2f3a5f;
}

.delete-agent-title-icon {
  width: 24px;
  height: 24px;
  margin-right: 8px;
}

.delete-agent-warning {
  color: #e6a23c;
  font-size: 24px;
  margin-top: 4px;
}

.delete-agent-message {
  flex: 1;
  color: #606266;
  font-size: 14px;
  line-height: 1.6;
}

.delete-agent-target {
  margin-top: 14px;
  padding: 10px 12px;
  border: 1px solid #ebeef5;
  border-radius: 4px;
  background: #f5f7fa;
  color: #303133;
  font-weight: 600;
  word-break: break-all;
}

.delete-agent-copy-guard {
  user-select: none;
  -webkit-user-select: none;
}

.delete-agent-input {
  margin-top: 16px;
}

.delete-agent-input::v-deep .el-input__inner {
  height: 42px;
  border-color: #d8dce8;
  border-radius: 4px;
  background: #fff;
  color: #303133;
  font-size: 14px;
}

.delete-agent-helper {
  min-height: 18px;
  margin-top: 6px;
  color: #f56c6c;
  font-size: 12px;
}

.delete-agent-footer {
  display: inline-flex;
  gap: 10px;
}

.delete-agent-dialog::v-deep .el-dialog {
  border-radius: 10px;
  overflow: hidden;
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.1);
}

.delete-agent-dialog::v-deep .el-dialog__header {
  padding: 16px 20px 12px;
  background: linear-gradient(135deg, #e2eeff, #edeafe);
  text-align: left;
}

.delete-agent-dialog::v-deep .el-dialog__headerbtn {
  top: 12px;
  right: 16px;
  width: 32px;
  height: 32px;
  border: none;
  border-radius: 50%;
  background: #fff;
  box-shadow: 0 2px 6px rgba(0, 0, 0, 0.12);
  display: flex;
  align-items: center;
  justify-content: center;
}

.delete-agent-dialog::v-deep .el-dialog__headerbtn .el-dialog__close {
  font-size: 18px;
  color: #666;
  position: static;
  transform: none;
}

.delete-agent-dialog::v-deep .el-dialog__headerbtn:hover {
  background: #fff;
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.18);
}

.delete-agent-dialog::v-deep .el-dialog__headerbtn:hover .el-dialog__close {
  color: #333;
}

.delete-agent-dialog::v-deep .el-dialog__body {
  padding: 28px 32px 20px;
}

.delete-agent-dialog::v-deep .el-dialog__footer {
  padding: 12px 32px 24px;
}

.delete-agent-cancel,
.delete-agent-confirm {
  min-width: 92px;
  height: 40px;
  padding: 0 20px;
  border-radius: 6px;
  font-size: 15px;
}

.delete-agent-cancel {
  color: #fff;
  background: #4d94f7;
  border: none;
}

.delete-agent-cancel:hover,
.delete-agent-cancel:focus {
  color: #fff;
  background: #4d94f7;
  opacity: 0.88;
}

.delete-agent-confirm {
  background: linear-gradient(to right, #4a7cfd, #8154fc);
  border: none;
}

.delete-agent-confirm:hover,
.delete-agent-confirm:focus {
  background: linear-gradient(to right, #4a7cfd, #8154fc);
  opacity: 0.88;
}

.delete-agent-confirm.is-disabled,
.delete-agent-confirm.is-disabled:hover,
.delete-agent-confirm.is-disabled:focus {
  background: linear-gradient(to right, #4a7cfd, #8154fc);
  border: none;
  opacity: 0.45;
}
</style>
