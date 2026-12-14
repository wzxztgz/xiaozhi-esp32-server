<template>
  <div class="excluded-accounts">
    <label :for="inputId">{{ $t('accountExclusions.label') }}</label>
    <el-select
      :id="inputId"
      :value="selectedIds"
      :disabled="disabled"
      :remote-method="searchUsers"
      :loading="loading"
      :placeholder="$t('accountExclusions.placeholder')"
      multiple
      filterable
      remote
      @visible-change="handleVisibility"
      @input="$emit('input', $event.join(','))"
    >
      <el-option
        v-for="id in optionIds"
        :key="id"
        :value="id"
        :label="labels[id] || id"
      />
    </el-select>
    <small>{{ $t(helpKey) }}</small>
  </div>
</template>

<script>
import Api from "@/apis/api";

export default {
  props: {
    inputId: { type: String, required: true },
    value: { type: String, default: '' },
    disabled: Boolean,
    helpKey: { type: String, default: 'accountExclusions.help' }
  },
  data() {
    return { results: [], labels: {}, loading: false, searchVersion: 0 };
  },
  computed: {
    selectedIds() {
      return this.value ? this.value.split(',') : [];
    },
    optionIds() {
      return [...new Set([...this.results, ...this.selectedIds])];
    }
  },
  mounted() {
    if (!this.value) return;
    Api.admin.getUserList({ page: 1, limit: this.selectedIds.length, userIds: this.value }, res => {
      if (res.data?.code !== 0) return;
      const selected = new Set(this.selectedIds);
      for (const user of res.data.data?.list || []) {
        const id = String(user.userid);
        if (selected.has(id)) this.$set(this.labels, id, this.formatLabel(user));
      }
    }, () => {});
  },
  methods: {
    formatLabel(user) {
      return user.mobile ? `${user.username} (${user.mobile})` : user.username;
    },
    handleVisibility(visible) {
      if (visible) this.searchUsers('');
    },
    searchUsers(username) {
      const version = ++this.searchVersion;
      this.loading = true;
      const onError = () => {
        if (version !== this.searchVersion) return;
        this.loading = false;
        this.results = [];
        this.$message.error(this.$t('accountExclusions.searchFailed'));
      };
      Api.admin.getUserList({ page: 1, limit: 50, username }, (res) => {
        if (version !== this.searchVersion) return;
        if (res.data?.code !== 0) {
          onError();
          return;
        }
        const users = res.data.data?.list || [];
        const labels = {};
        this.selectedIds.forEach(id => {
          if (this.labels[id]) labels[id] = this.labels[id];
        });
        this.results = users.map(user => {
          const id = String(user.userid);
          labels[id] = this.formatLabel(user);
          return id;
        });
        this.labels = labels;
        this.loading = false;
      }, onError);
    }
  }
};
</script>

<style scoped>
.excluded-accounts {
  display: grid;
  gap: 6px;
  margin-top: 16px;
}

.excluded-accounts small {
  color: #606266;
}
</style>
