<template>
    <div class="welcome">
        <HeaderBar />
        <div class="main-wrapper">
            <div class="content-panel">
                <div class="content-area">
                    <el-card class="params-card" shadow="never">
                        <div class="operation-header">
                            <h2 class="page-title">{{ $t('otaManagement.firmwareManagement') }}</h2>
                            <div class="right-operations">
                                <el-select
                                    v-model="filterStatus"
                                    clearable
                                    class="status-select"
                                    :placeholder="$t('otaManagement.statusFilterPlaceholder')"
                                    @change="handleSearch"
                                >
                                    <el-option :label="$t('otaManagement.statusDraft')" value="draft" />
                                    <el-option :label="$t('otaManagement.statusPublished')" value="published" />
                                    <el-option :label="$t('otaManagement.statusPaused')" value="paused" />
                                    <el-option :label="$t('otaManagement.statusEnded')" value="ended" />
                                </el-select>
                                <el-input
                                    :placeholder="$t('otaManagement.searchPlaceholder')"
                                    v-model="searchName"
                                    class="search-input"
                                    @keyup.enter.native="handleSearch"
                                    clearable
                                />
                                <CustomButton icon="el-icon-search" type="confirm" @click="handleSearch">
                                    {{ $t('otaManagement.search') }}
                                </CustomButton>
                            </div>
                        </div>

                        <CustomTable
                            ref="paramsTable"
                            :data="releaseList"
                            :columns="tableColumns"
                            :loading="loading"
                            :show-selection="false"
                            :show-operations="true"
                            :operations-label="$t('otaManagement.action')"
                            :operations-width="260"
                            :total="total"
                            :current-page="currentPage"
                            :page-size="pageSize"
                            :page-size-options="pageSizeOptions"
                            @size-change="handlePageSizeChange"
                            @page-change="goToPage"
                        >
                            <template slot="type" slot-scope="scope">
                                {{ getFirmwareTypeName(scope.row.type) }}
                            </template>
                            <template slot="source" slot-scope="scope">
                                <el-tag size="mini" :type="scope.row.source === 'upstream' ? 'primary' : 'warning'">
                                    {{ scope.row.source === 'upstream' ? $t('otaManagement.sourceUpstream') : $t('otaManagement.sourceUpload') }}
                                </el-tag>
                            </template>
                            <template slot="status" slot-scope="scope">
                                <el-tag size="mini" :type="statusTagType(scope.row.status)">
                                    {{ statusLabel(scope.row.status) }}
                                </el-tag>
                            </template>
                            <template slot="audienceType" slot-scope="scope">
                                <span v-if="scope.row.audienceType === 'users'">
                                    {{ $t('otaManagement.audienceUsersCount', { count: (scope.row.targetUserIds || []).length }) }}
                                </span>
                                <span v-else>{{ $t('otaManagement.audienceAll') }}</span>
                            </template>
                            <template slot="size" slot-scope="scope">
                                {{ formatFileSize(scope.row.size) }}
                            </template>
                            <template slot="sha256" slot-scope="scope">
                                <el-tooltip v-if="scope.row.sha256" :content="scope.row.sha256" placement="top">
                                    <span class="sha-text">{{ scope.row.sha256.slice(0, 12) }}...</span>
                                </el-tooltip>
                                <span v-else>-</span>
                            </template>
                            <template slot="publishedAt" slot-scope="scope">
                                {{ scope.row.publishedAt ? formatDate(scope.row.publishedAt) : '-' }}
                            </template>
                            <template slot="createDate" slot-scope="scope">
                                {{ formatDate(scope.row.createDate) }}
                            </template>
                            <template slot="operations" slot-scope="scope">
                                <el-button
                                    v-if="scope.row.status === 'draft' || scope.row.status === 'paused'"
                                    size="mini"
                                    type="text"
                                    @click="openPublishDialog(scope.row)"
                                >
                                    {{ $t('otaManagement.publish') }}
                                </el-button>
                                <el-button
                                    v-if="scope.row.status === 'published'"
                                    size="mini"
                                    type="text"
                                    @click="openPublishDialog(scope.row)"
                                >
                                    {{ $t('otaManagement.editAudience') }}
                                </el-button>
                                <el-button
                                    v-if="scope.row.status === 'published'"
                                    size="mini"
                                    type="text"
                                    @click="pauseRelease(scope.row)"
                                >
                                    {{ $t('otaManagement.pause') }}
                                </el-button>
                                <el-button
                                    v-if="scope.row.status !== 'ended'"
                                    size="mini"
                                    type="text"
                                    @click="endRelease(scope.row)"
                                >
                                    {{ $t('otaManagement.end') }}
                                </el-button>
                                <el-button size="mini" type="text" @click="openProgressDialog(scope.row)">
                                    {{ $t('otaManagement.progress') }}
                                </el-button>
                                <el-button
                                    v-if="scope.row.status !== 'ended'"
                                    size="mini"
                                    type="text"
                                    @click="editRelease(scope.row)"
                                >
                                    {{ $t('otaManagement.edit') }}
                                </el-button>
                                <el-button size="mini" type="text" @click="downloadFirmware(scope.row)">
                                    {{ $t('otaManagement.download') }}
                                </el-button>
                            </template>
                            <template slot="footer-btns">
                                <div class="ctrl_btn">
                                    <CustomButton
                                        type="confirm"
                                        icon="el-icon-refresh"
                                        size="small"
                                        :disabled="syncingUpstream"
                                        @click="handleSyncUpstream"
                                    >
                                        {{ syncingUpstream ? $t('otaManagement.syncingUpstream') : $t('otaManagement.syncUpstream') }}
                                    </CustomButton>
                                    <CustomButton type="add" icon="el-icon-upload2" size="small" @click="showAddDialog">
                                        {{ $t('otaManagement.emergencyUpload') }}
                                    </CustomButton>
                                </div>
                            </template>
                        </CustomTable>
                    </el-card>
                </div>
            </div>
        </div>

        <!-- 紧急上传草稿 / 编辑发布单对话框 -->
        <firmware-dialog
            ref="firmwareDialog"
            :title="dialogTitle"
            :visible.sync="dialogVisible"
            :form="firmwareForm"
            :firmware-types="firmwareTypes"
            @submit="handleSubmit"
            @cancel="dialogVisible = false"
        />

        <!-- 投放 / 选择受众对话框 -->
        <el-dialog
            :title="$t('otaManagement.publishDialogTitle')"
            :visible.sync="publishDialogVisible"
            width="520px"
            :close-on-click-modal="false"
        >
            <div v-if="currentRelease" class="release-summary">
                <span><strong>{{ currentRelease.releaseName }}</strong></span>
                <el-tag size="mini" style="margin-left: 8px;">{{ getFirmwareTypeName(currentRelease.type) }}</el-tag>
                <el-tag size="mini" type="success" style="margin-left: 6px;">v{{ currentRelease.version }}</el-tag>
            </div>
            <el-form label-width="100px" size="small" style="margin-top: 16px;">
                <el-form-item :label="$t('otaManagement.audience')">
                    <el-radio-group v-model="publishForm.audienceType">
                        <el-radio label="all">{{ $t('otaManagement.audienceAll') }}</el-radio>
                        <el-radio label="users">{{ $t('otaManagement.audienceUsers') }}</el-radio>
                    </el-radio-group>
                </el-form-item>
                <el-form-item v-if="publishForm.audienceType === 'users'" :label="$t('otaManagement.selectUsers')">
                    <el-select
                        v-model="publishForm.targetUserIds"
                        multiple
                        filterable
                        remote
                        :remote-method="searchUsers"
                        :loading="userSearchLoading"
                        :placeholder="$t('otaManagement.selectUsersPlaceholder')"
                        style="width: 100%;"
                    >
                        <el-option
                            v-for="user in userOptions"
                            :key="String(user.userid)"
                            :label="formatUserOptionLabel(user)"
                            :value="String(user.userid)"
                        />
                    </el-select>
                </el-form-item>
            </el-form>
            <div class="publish-tip">
                <i class="el-icon-info"></i>
                <span>{{ $t('otaManagement.publishAutoPauseTip') }}</span>
            </div>
            <span slot="footer" class="dialog-footer">
                <el-button size="small" @click="publishDialogVisible = false">{{ $t('common.cancel') }}</el-button>
                <el-button size="small" type="primary" :loading="publishing" @click="confirmPublish">
                    {{ $t('otaManagement.confirmPublish') }}
                </el-button>
            </span>
        </el-dialog>

        <!-- 按账号升级进度对话框 -->
        <el-dialog
            :title="$t('otaManagement.progressDialogTitle')"
            :visible.sync="progressDialogVisible"
            width="760px"
        >
            <div v-loading="progressLoading">
                <div v-if="progressData" class="progress-header">
                    <div class="progress-meta">
                        <strong>{{ progressData.releaseName }}</strong>
                        <el-tag size="mini" style="margin-left: 8px;">{{ getFirmwareTypeName(progressData.type) }}</el-tag>
                        <el-tag size="mini" type="success" style="margin-left: 6px;">v{{ progressData.version }}</el-tag>
                    </div>
                    <div class="progress-stats">
                        <el-tag size="small" type="info">
                            {{ $t('otaManagement.totalTargetCount') }}: {{ progressData.totalTargetCount }}
                        </el-tag>
                        <el-tag size="small" type="success">
                            {{ $t('otaManagement.totalUpgradedCount') }}: {{ progressData.totalUpgradedCount }}
                        </el-tag>
                        <el-tag size="small" type="warning">
                            {{ $t('otaManagement.totalPendingCount') }}: {{ progressData.totalPendingCount }}
                        </el-tag>
                        <el-button size="mini" icon="el-icon-refresh" @click="refreshProgress">
                            {{ $t('otaManagement.refresh') }}
                        </el-button>
                    </div>
                </div>
                <el-table
                    :data="(progressData && progressData.accounts) || []"
                    border
                    size="small"
                    max-height="360"
                    :empty-text="$t('otaManagement.noProgressData')"
                >
                    <el-table-column prop="username" :label="$t('otaManagement.accountUsername')" min-width="140" />
                    <el-table-column :label="$t('otaManagement.accountMobile')" min-width="140">
                        <template slot-scope="scope">
                            {{ scope.row.maskedMobile || '-' }}
                        </template>
                    </el-table-column>
                    <el-table-column prop="targetCount" :label="$t('otaManagement.targetDeviceCount')" width="110" align="center" />
                    <el-table-column prop="upgradedCount" :label="$t('otaManagement.upgradedDeviceCount')" width="110" align="center" />
                    <el-table-column prop="pendingCount" :label="$t('otaManagement.pendingDeviceCount')" width="110" align="center" />
                </el-table>
            </div>
            <span slot="footer" class="dialog-footer">
                <el-button size="small" @click="progressDialogVisible = false">{{ $t('button.close') }}</el-button>
            </span>
        </el-dialog>

        <el-footer>
            <version-footer />
        </el-footer>
    </div>
</template>

<script>
import Api from "@/apis/api";
import FirmwareDialog from "@/components/FirmwareDialog.vue";
import HeaderBar from "@/components/HeaderBar.vue";
import VersionFooter from "@/components/VersionFooter.vue";
import CustomButton from "@/components/CustomButton.vue";
import CustomTable from "@/components/CustomTable.vue";
import { formatDate, formatFileSize } from "@/utils/format";

export default {
    components: { HeaderBar, FirmwareDialog, VersionFooter, CustomButton, CustomTable },
    data() {
        return {
            searchName: "",
            filterStatus: "",
            loading: false,
            syncingUpstream: false,
            releaseList: [],
            currentPage: 1,
            pageSize: 10,
            pageSizeOptions: [10, 20, 50, 100],
            total: 0,
            dialogVisible: false,
            dialogTitle: "",
            firmwareForm: {
                id: null,
                firmwareName: "",
                type: "",
                version: "",
                size: 0,
                remark: "",
                firmwarePath: ""
            },
            firmwareTypes: [],
            tableColumns: [],
            // Publish dialog state
            publishDialogVisible: false,
            publishing: false,
            currentRelease: null,
            publishForm: {
                audienceType: "all",
                targetUserIds: []
            },
            userSearchLoading: false,
            userOptions: [],
            // Progress dialog state
            progressDialogVisible: false,
            progressLoading: false,
            progressReleaseId: null,
            progressData: null
        };
    },
    created() {
        this.initTableColumns();
        this.fetchReleaseList();
        this.getFirmwareTypes();
    },
    methods: {
        initTableColumns() {
            this.tableColumns = [
                { prop: "releaseName", label: this.$t("otaManagement.releaseName"), align: "center" },
                { prop: "type", label: this.$t("otaManagement.firmwareType"), align: "center" },
                { prop: "version", label: this.$t("otaManagement.version"), align: "center" },
                { prop: "source", label: this.$t("otaManagement.source"), align: "center" },
                { prop: "status", label: this.$t("otaManagement.status"), align: "center" },
                { prop: "audienceType", label: this.$t("otaManagement.audience"), align: "center" },
                { prop: "size", label: this.$t("otaManagement.fileSize"), align: "center" },
                { prop: "sha256", label: this.$t("otaManagement.sha256"), align: "center" },
                { prop: "publishedAt", label: this.$t("otaManagement.publishedAt"), align: "center" },
                { prop: "createDate", label: this.$t("otaManagement.createTime"), align: "center" }
            ];
        },
        statusTagType(status) {
            if (status === "published") return "success";
            if (status === "paused") return "warning";
            if (status === "ended") return "danger";
            return "info";
        },
        statusLabel(status) {
            if (status === "published") return this.$t("otaManagement.statusPublished");
            if (status === "paused") return this.$t("otaManagement.statusPaused");
            if (status === "ended") return this.$t("otaManagement.statusEnded");
            return this.$t("otaManagement.statusDraft");
        },
        handlePageSizeChange(val) {
            this.pageSize = val;
            this.currentPage = 1;
            this.fetchReleaseList();
        },
        fetchReleaseList() {
            this.loading = true;
            const params = {
                page: this.currentPage,
                limit: this.pageSize,
                keyword: this.searchName || ""
            };
            if (this.filterStatus) {
                params.status = this.filterStatus;
            }
            Api.ota.getReleaseList(
                params,
                (res) => {
                    this.loading = false;
                    const body = res.data;
                    if (body.code === 0) {
                        this.releaseList = (body.data && body.data.list) || [];
                        this.total = (body.data && body.data.total) || 0;
                    } else {
                        this.releaseList = [];
                        this.total = 0;
                        this.$message.error({
                            message: body.msg || this.$t("otaManagement.fetchFirmwareListFailed"),
                            showClose: true
                        });
                    }
                },
                (err) => {
                    this.loading = false;
                    this.$message.error({
                        message: (err && err.data && err.data.msg) || this.$t("otaManagement.fetchFirmwareListFailed"),
                        showClose: true
                    });
                }
            );
        },
        handleSearch() {
            this.currentPage = 1;
            this.fetchReleaseList();
        },
        showAddDialog() {
            this.dialogTitle = this.$t("otaManagement.emergencyUpload");
            this.firmwareForm = {
                id: null,
                firmwareName: "",
                type: "",
                version: "",
                size: 0,
                remark: "",
                firmwarePath: ""
            };
            this.dialogVisible = true;
        },
        editRelease(row) {
            this.dialogTitle = this.$t("otaManagement.editFirmware");
            this.firmwareForm = {
                id: row.id,
                firmwareName: row.releaseName,
                type: row.type,
                version: row.version,
                size: row.size,
                remark: row.remark || "",
                firmwarePath: row.firmwarePath
            };
            this.dialogVisible = true;
        },
        handleSubmit(form) {
            if (form.id) {
                Api.ota.updateRelease(
                    form.id,
                    {
                        releaseName: form.firmwareName,
                        remark: form.remark
                    },
                    (res) => {
                        const body = res.data;
                        if (body.code === 0) {
                            this.$message.success({
                                message: this.$t("otaManagement.updateSuccess"),
                                showClose: true
                            });
                            this.dialogVisible = false;
                            this.fetchReleaseList();
                        } else {
                            this.$message.error({
                                message: body.msg || this.$t("otaManagement.updateFailed"),
                                showClose: true
                            });
                        }
                        this.$refs.firmwareDialog?.resetSaving();
                    },
                    (err) => {
                        this.$message.error({
                            message: (err && err.data && err.data.msg) || this.$t("otaManagement.updateFailed"),
                            showClose: true
                        });
                        this.$refs.firmwareDialog?.resetSaving();
                    }
                );
            } else {
                Api.ota.createRelease(
                    {
                        releaseName: form.firmwareName,
                        type: form.type,
                        version: form.version,
                        firmwarePath: form.firmwarePath,
                        remark: form.remark
                    },
                    (res) => {
                        const body = res.data;
                        if (body.code === 0) {
                            this.$message.success({
                                message: this.$t("otaManagement.draftCreatedSuccess"),
                                showClose: true
                            });
                            this.dialogVisible = false;
                            this.fetchReleaseList();
                        } else {
                            this.$message.error({
                                message: body.msg || this.$t("otaManagement.addFailed"),
                                showClose: true
                            });
                        }
                        this.$refs.firmwareDialog?.resetSaving();
                    },
                    (err) => {
                        this.$message.error({
                            message: (err && err.data && err.data.msg) || this.$t("otaManagement.addFailed"),
                            showClose: true
                        });
                        this.$refs.firmwareDialog?.resetSaving();
                    }
                );
            }
        },
        handleSyncUpstream() {
            if (this.syncingUpstream) return;
            this.syncingUpstream = true;
            Api.ota.syncUpstream(
                (res) => {
                    this.syncingUpstream = false;
                    const body = res.data;
                    if (body.code === 0) {
                        const result = body.data || {};
                        const summary = this.$t("otaManagement.syncUpstreamSummary", {
                            created: result.syncedCount || 0,
                            skipped: result.skippedCount || 0,
                            failed: result.failedCount || 0
                        });
                        if ((result.failedCount || 0) > 0) {
                            this.$message.warning({ message: summary, showClose: true, duration: 5000 });
                        } else {
                            this.$message.success({ message: summary, showClose: true });
                        }
                        this.fetchReleaseList();
                    } else {
                        this.$message.error({
                            message: body.msg || this.$t("otaManagement.syncUpstreamFailed"),
                            showClose: true
                        });
                    }
                },
                (err) => {
                    this.syncingUpstream = false;
                    this.$message.error({
                        message: (err && err.data && err.data.msg) || this.$t("otaManagement.syncUpstreamFailed"),
                        showClose: true
                    });
                }
            );
        },
        openPublishDialog(row) {
            this.currentRelease = row;
            this.publishForm = {
                audienceType: row.audienceType === "users" ? "users" : "all",
                targetUserIds: (row.targetUserIds || []).map((id) => String(id))
            };
            this.publishDialogVisible = true;
            this.searchUsers("");
        },
        searchUsers(query) {
            this.userSearchLoading = true;
            Api.admin.getUserList(
                {
                    page: 1,
                    limit: 50,
                    username: query || ""
                },
                (res) => {
                    this.userSearchLoading = false;
                    const body = res.data;
                    if (body && body.code === 0) {
                        const list = (body.data && body.data.list) || [];
                        // Merge with any previously selected options so labels don't vanish
                        const existingMap = new Map(this.userOptions.map((u) => [String(u.userid), u]));
                        list.forEach((u) => existingMap.set(String(u.userid), u));
                        this.userOptions = Array.from(existingMap.values());
                    }
                }
            );
        },
        formatUserOptionLabel(user) {
            if (user.mobile) {
                return `${user.username} (${user.mobile})`;
            }
            return user.username;
        },
        confirmPublish() {
            if (!this.currentRelease) return;
            if (this.publishForm.audienceType === "users" && this.publishForm.targetUserIds.length === 0) {
                this.$message.warning(this.$t("otaManagement.audienceUsersRequired"));
                return;
            }
            this.publishing = true;
            const payload = {
                audienceType: this.publishForm.audienceType,
                userIds: this.publishForm.audienceType === "users" ? this.publishForm.targetUserIds : []
            };
            Api.ota.publishRelease(
                this.currentRelease.id,
                payload,
                (res) => {
                    this.publishing = false;
                    const body = res.data;
                    if (body.code === 0) {
                        this.$message.success({
                            message: this.$t("otaManagement.publishSuccess"),
                            showClose: true
                        });
                        this.publishDialogVisible = false;
                        this.fetchReleaseList();
                    } else {
                        this.$message.error({
                            message: body.msg || this.$t("otaManagement.publishFailed"),
                            showClose: true
                        });
                    }
                },
                (err) => {
                    this.publishing = false;
                    this.$message.error({
                        message: (err && err.data && err.data.msg) || this.$t("otaManagement.publishFailed"),
                        showClose: true
                    });
                }
            );
        },
        pauseRelease(row) {
            this.$confirm(
                this.$t("otaManagement.confirmPause", { name: row.releaseName }),
                this.$t("common.warning"),
                {
                    confirmButtonText: this.$t("common.confirm"),
                    cancelButtonText: this.$t("common.cancel"),
                    type: "warning"
                }
            ).then(() => {
                Api.ota.pauseRelease(
                    row.id,
                    (res) => {
                        const body = res.data;
                        if (body.code === 0) {
                            this.$message.success(this.$t("otaManagement.pauseSuccess"));
                            this.fetchReleaseList();
                        } else {
                            this.$message.error(body.msg || this.$t("otaManagement.pauseFailed"));
                        }
                    },
                    (err) => {
                        this.$message.error((err && err.data && err.data.msg) || this.$t("otaManagement.pauseFailed"));
                    }
                );
            }).catch(() => {});
        },
        endRelease(row) {
            this.$confirm(
                this.$t("otaManagement.confirmEnd", { name: row.releaseName }),
                this.$t("common.warning"),
                {
                    confirmButtonText: this.$t("common.confirm"),
                    cancelButtonText: this.$t("common.cancel"),
                    type: "warning"
                }
            ).then(() => {
                Api.ota.endRelease(
                    row.id,
                    (res) => {
                        const body = res.data;
                        if (body.code === 0) {
                            this.$message.success(this.$t("otaManagement.endSuccess"));
                            this.fetchReleaseList();
                        } else {
                            this.$message.error(body.msg || this.$t("otaManagement.endFailed"));
                        }
                    },
                    (err) => {
                        this.$message.error((err && err.data && err.data.msg) || this.$t("otaManagement.endFailed"));
                    }
                );
            }).catch(() => {});
        },
        openProgressDialog(row) {
            this.progressReleaseId = row.id;
            this.progressData = null;
            this.progressDialogVisible = true;
            this.refreshProgress();
        },
        refreshProgress() {
            if (!this.progressReleaseId) return;
            this.progressLoading = true;
            Api.ota.getReleaseProgress(
                this.progressReleaseId,
                (res) => {
                    this.progressLoading = false;
                    const body = res.data;
                    if (body.code === 0) {
                        this.progressData = body.data;
                    } else {
                        this.$message.error(body.msg || this.$t("otaManagement.fetchProgressFailed"));
                    }
                },
                (err) => {
                    this.progressLoading = false;
                    this.$message.error((err && err.data && err.data.msg) || this.$t("otaManagement.fetchProgressFailed"));
                }
            );
        },
        goToPage(page) {
            if (page !== this.currentPage) {
                this.currentPage = page;
                this.fetchReleaseList();
            }
        },
        downloadFirmware(release) {
            if (!release || !release.id) {
                this.$message.error(this.$t("otaManagement.incompleteFirmwareInfo"));
                return;
            }
            Api.ota.getReleaseDownloadUrl(
                release.id,
                (res) => {
                    if (res.data.code === 0) {
                        const uuid = res.data.data;
                        const baseUrl = process.env.VUE_APP_API_BASE_URL || "";
                        window.open(`${window.location.origin}${baseUrl}/otaMag/download/${uuid}`);
                    } else {
                        this.$message.error(res.data.msg || this.$t("otaManagement.getDownloadUrlFailed"));
                    }
                },
                () => {
                    this.$message.error(this.$t("otaManagement.getDownloadUrlFailed"));
                }
            );
        },
        formatDate,
        formatFileSize,
        async getFirmwareTypes() {
            try {
                const res = await Api.dict.getDictDataByType("FIRMWARE_TYPE");
                this.firmwareTypes = res.data;
            } catch (error) {
                console.error("获取固件类型失败:", error);
                this.$message.error(error.message || this.$t("otaManagement.getFirmwareTypesFailed"));
            }
        },
        getFirmwareTypeName(type) {
            const firmwareType = this.firmwareTypes.find((item) => item.key === type);
            return firmwareType ? firmwareType.name : type;
        }
    }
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
    background-size: cover;
    background: #eff4ff;
    -webkit-background-size: cover;
    -o-background-size: cover;
    overflow: hidden;
}

.main-wrapper {
    height: calc(100vh - 63px - 35px);
    padding: 20px 22px 0;
    position: relative;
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

.status-select {
    width: 140px;
}

.search-input {
    width: 240px;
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

.params-card {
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

.ctrl_btn {
    display: flex;
    gap: 8px;
}

.sha-text {
    font-family: monospace;
    font-size: 12px;
    color: #606266;
}

.release-summary {
    display: flex;
    align-items: center;
    padding: 10px 12px;
    background: #f5f7fa;
    border-radius: 6px;
}

.publish-tip {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: 12px;
    color: #909399;
    padding: 8px 10px;
    background: #f8f9fc;
    border-radius: 4px;
}

.progress-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 10px;
    margin-bottom: 14px;
}

.progress-stats {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
}

:deep(.el-table .el-button--text) {
    color: #7079aa;
}

:deep(.el-table .el-button--text:hover) {
    color: #5a64b5;
}
</style>
