<template>
  <span class="role-tags">
    <template v-if="roles.length">
      <el-tag v-for="role in roles" :key="role" :type="tagType(role)" size="small">{{ roleLabel(role) }}</el-tag>
    </template>
    <el-tag v-else type="info" size="small">{{ $t('roleManagement.user') }}</el-tag>
  </span>
</template>

<script>
const ROLE_META = {
  1: { label: "roleManagement.superAdmin", type: "danger" },
  2: { label: "roleManagement.admin", type: "warning" },
  3: { label: "roleManagement.otaAdmin", type: "" },
};

export default {
  name: "RoleTags",
  props: {
    roleTypes: { type: Array, default: () => [] },
  },
  computed: {
    roles() {
      return (this.roleTypes || []).filter((role) => ROLE_META[role]);
    },
  },
  methods: {
    roleLabel(role) {
      return this.$t(ROLE_META[role].label);
    },
    tagType(role) {
      return ROLE_META[role].type;
    },
  },
};
</script>

<style scoped>
.role-tags {
  display: inline-flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 4px;
}
</style>
