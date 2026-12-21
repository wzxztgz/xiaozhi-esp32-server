<template>
  <div class="welcome">
    <HeaderBar />
    <div class="main-wrapper">
      <div class="content-panel">
        <div class="content-area">
          <el-card class="user-card" shadow="never">
            <div class="operation-header">
              <h2 class="page-title">{{ $t('roleManagement.pageTitle') }}</h2>
              <div class="right-operations">
                <el-input :placeholder="$t('user.usernamePlaceholder')" v-model="searchPhone" class="search-input" clearable
                  @keyup.enter.native="handleSearch" />
                <CustomButton icon="el-icon-plus" type="add" @click="openCreateDialog">{{ $t('user.addUser') }}
                </CustomButton>
                <CustomButton icon="el-icon-search" type="confirm" @click="handleSearch">{{ $t('user.search') }}
                </CustomButton>
              </div>
            </div>
            <div class="role-cards">
              <div class="role-card">
                <div class="role-name">{{ $t('roleManagement.superAdmin') }}</div>
                <div class="role-desc">{{ $t('roleManagement.superAdminDesc') }}</div>
              </div>
              <div class="role-card">
                <div class="role-name">{{ $t('roleManagement.admin') }}</div>
                <div class="role-desc">{{ $t('roleManagement.adminDesc') }}</div>
              </div>
              <div class="role-card">
                <div class="role-name">{{ $t('roleManagement.otaAdmin') }}</div>
                <div class="role-desc">{{ $t('roleManagement.otaAdminDesc') }}</div>
              </div>
              <div class="role-card">
                <div class="role-name">{{ $t('roleManagement.user') }}</div>
                <div class="role-desc">{{ $t('roleManagement.userDesc') }}</div>
              </div>
            </div>
            <CustomTable ref="userTable" :data="userList" :columns="tableColumns" :loading="loading"
              :loading-text="$t('modelConfig.loading')" :show-operations="true" :operations-label="$t('modelConfig.action')"
              :operations-width="140" :total="total" :current-page="currentPage" :page-size="pageSize"
              :page-size-options="pageSizeOptions" @size-change="handlePageSizeChange" @page-change="goToPage">
              <template slot="mobile" slot-scope="scope">
                <span>{{ scope.row.mobile || '-' }}</span>
              </template>
              <template slot="roleType" slot-scope="scope">
                <el-tag v-if="scope.row.roleType === 1" type="danger">{{ $t('roleManagement.superAdmin') }}</el-tag>
                <el-tag v-else-if="scope.row.roleType === 2" type="warning">{{ $t('roleManagement.admin') }}</el-tag>
                <el-tag v-else-if="scope.row.roleType === 3">{{ $t('roleManagement.otaAdmin') }}</el-tag>
                <el-tag v-else type="info">{{ $t('roleManagement.user') }}</el-tag>
              </template>
              <template slot="status" slot-scope="scope">
                <el-tag v-if="scope.row.status === 1" type="success">{{ $t('user.normal') }}</el-tag>
                <el-tag v-else type="danger">{{ $t('user.disabled') }}</el-tag>
              </template>
              <template slot="operations" slot-scope="scope">
                <el-button v-if="canChangeRole(scope.row)" size="mini" type="text" @click="openRoleDialog(scope.row)">
                  {{ $t('roleManagement.changeRole') }}
                </el-button>
              </template>
            </CustomTable>
          </el-card>
        </div>
      </div>
    </div>
    <el-dialog :title="$t('user.addUserTitle')" :visible.sync="createVisible" width="460px" append-to-body>
      <el-form label-width="80px">
        <el-form-item :label="$t('user.username')">
          <el-input v-model="createForm.username" maxlength="50" :placeholder="$t('user.usernamePlaceholder')" />
        </el-form-item>
        <el-form-item :label="$t('user.password')">
          <el-input v-model="createForm.password" show-password :placeholder="$t('user.passwordPlaceholder')" />
        </el-form-item>
        <el-form-item :label="$t('roleManagement.role')">
          <el-select v-model="createForm.roleType" style="width: 100%" :placeholder="$t('roleManagement.selectRole')">
            <el-option :value="2" :label="$t('roleManagement.admin')" />
            <el-option :value="3" :label="$t('roleManagement.otaAdmin')" />
            <el-option :value="0" :label="$t('roleManagement.user')" />
          </el-select>
        </el-form-item>
      </el-form>
      <span slot="footer">
        <el-button @click="createVisible = false">{{ $t('common.cancel') }}</el-button>
        <el-button type="primary" @click="submitCreate">{{ $t('common.confirm') }}</el-button>
      </span>
    </el-dialog>
    <el-dialog :title="$t('roleManagement.changeRoleTitle')" :visible.sync="dialogVisible" width="420px"
      append-to-body>
      <el-form label-width="80px">
        <el-form-item :label="$t('user.username')">
          <span>{{ currentUser.username }}</span>
        </el-form-item>
        <el-form-item :label="$t('roleManagement.role')">
          <el-select v-model="selectedRole" style="width: 100%" :placeholder="$t('roleManagement.selectRole')">
            <el-option :value="2" :label="$t('roleManagement.admin')" />
            <el-option :value="3" :label="$t('roleManagement.otaAdmin')" />
            <el-option :value="0" :label="$t('roleManagement.user')" />
          </el-select>
        </el-form-item>
      </el-form>
      <span slot="footer">
        <el-button @click="dialogVisible = false">{{ $t('common.cancel') }}</el-button>
        <el-button type="primary" @click="submitRole">{{ $t('common.confirm') }}</el-button>
      </span>
    </el-dialog>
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
import CustomTable from "@/components/CustomTable.vue";
import { mapState } from "vuex";

// 0 普通用户 2 普通管理员 3 OTA管理员；超级管理员不可指定
const ASSIGNABLE_ROLES = [0, 2, 3];

export default {
  components: { HeaderBar, VersionFooter, CustomButton, CustomTable },
  data() {
    return {
      searchPhone: "",
      userList: [],
      pageSizeOptions: [10, 20, 50, 100],
      currentPage: 1,
      pageSize: 10,
      total: 0,
      loading: false,
      tableColumns: [],
      dialogVisible: false,
      currentUser: {},
      selectedRole: 0,
      createVisible: false,
      createForm: {
        username: "",
        password: "",
        roleType: 2,
      },
    };
  },
  computed: {
    ...mapState(["userInfo"]),
  },
  created() {
    this.initTableColumns();
    this.fetchUsers();
  },
  methods: {
    initTableColumns() {
      this.tableColumns = [
        { prop: "username", label: this.$t("user.username"), align: "center" },
        { prop: "mobile", label: this.$t("user.mobile"), align: "center" },
        { prop: "roleType", label: this.$t("roleManagement.role"), align: "center" },
        { prop: "status", label: this.$t("user.status"), align: "center" },
        { prop: "createDate", label: this.$t("user.createDate"), align: "center" },
      ];
    },
    handlePageSizeChange(val) {
      this.pageSize = val;
      this.currentPage = 1;
      this.fetchUsers();
    },
    goToPage(page) {
      this.currentPage = page;
      this.fetchUsers();
    },
    handleSearch() {
      this.currentPage = 1;
      this.fetchUsers();
    },
    fetchUsers() {
      this.loading = true;
      Api.admin.getUserList(
        {
          page: this.currentPage,
          limit: this.pageSize,
          username: this.searchPhone,
        },
        ({ data }) => {
          this.loading = false;
          if (data.code === 0) {
            this.userList = data.data.list;
            this.total = data.data.total;
          }
        }
      );
    },
    canChangeRole(row) {
      const selfId = this.userInfo && this.userInfo.id;
      return String(row.userid) !== String(selfId);
    },
    openRoleDialog(row) {
      if (!this.canChangeRole(row)) {
        return;
      }
      this.currentUser = row;
      this.selectedRole = ASSIGNABLE_ROLES.includes(row.roleType) ? row.roleType : 0;
      this.dialogVisible = true;
    },
    submitRole() {
      if (!ASSIGNABLE_ROLES.includes(this.selectedRole)) {
        this.$message.warning(this.$t("roleManagement.selectRole"));
        return;
      }
      Api.admin.changeUserRole(this.currentUser.userid, this.selectedRole, ({ data }) => {
        if (data.code === 0) {
          this.$message.success(this.$t("roleManagement.changeSuccess"));
          this.dialogVisible = false;
          this.fetchUsers();
        }
      });
    },
    openCreateDialog() {
      this.createForm = { username: "", password: "", roleType: 2 };
      this.createVisible = true;
    },
    submitCreate() {
      const username = (this.createForm.username || "").trim();
      const password = this.createForm.password || "";
      if (!username) {
        this.$message.warning(this.$t("user.usernameRequired"));
        return;
      }
      if (!password) {
        this.$message.warning(this.$t("user.passwordRequired"));
        return;
      }
      Api.admin.createUser(
        { username, password, roleType: this.createForm.roleType },
        ({ data }) => {
          if (data.code === 0) {
            this.$message.success(this.$t("user.addSuccess"));
            this.createVisible = false;
            this.currentPage = 1;
            this.fetchUsers();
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
  padding: 0 0 16px 0;
}

.page-title {
  font-weight: 500;
  font-size: 24px;
  margin: 0;
}

.right-operations {
  display: flex;
  gap: 10px;
  margin-left: auto;
}

.search-input {
  width: 240px;
}

.role-cards {
  display: flex;
  gap: 12px;
  margin-bottom: 16px;
  text-align: left;
}

.role-card {
  flex: 1;
  background: #f7f8fc;
  border-radius: 8px;
  padding: 12px 14px;
}

.role-name {
  font-weight: 600;
  margin-bottom: 6px;
  color: #303133;
}

.role-desc {
  font-size: 13px;
  line-height: 1.5;
  color: #606266;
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
  overflow: auto;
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

:deep(.el-table .el-button--text) {
  color: #7079aa !important;
}
</style>
