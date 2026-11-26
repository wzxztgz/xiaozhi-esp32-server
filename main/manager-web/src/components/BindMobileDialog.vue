<template>
  <CustomDialog
    :title="$t('bindMobile.title')"
    :visible.sync="dialogVisible"
    width="560px"
    @open="handleOpen"
    @cancel="cancel"
    @confirm="confirm"
  >
    <div class="bind-mobile-form">
      <div class="status-row">
        <span class="status-label">{{ $t('bindMobile.currentStatus') }}：</span>
        <span v-if="userInfo.mobileBound" class="status-value bound">{{ userInfo.maskedMobile }}</span>
        <span v-else class="status-value unbound">{{ $t('bindMobile.unbound') }}</span>
      </div>

      <div class="status-row switch-row">
        <span class="status-label">{{ $t('bindMobile.smsOtaSwitch') }}：</span>
        <el-switch
          :value="smsOtaChecked"
          :disabled="!userInfo.mobileBound || switchingSms"
          @change="handleSmsOtaChange"
        />
        <span class="switch-hint">
          {{ userInfo.mobileBound ? $t('bindMobile.smsOtaHint') : $t('bindMobile.smsOtaNeedMobile') }}
        </span>
      </div>

      <el-divider />

      <div v-if="userInfo.registrationMobile" class="reg-mobile-row">
        <el-checkbox v-model="useRegistrationMobile">
          {{ $t('bindMobile.useRegistrationMobile') }} ({{ userInfo.registrationMobile }})
        </el-checkbox>
      </div>

      <div v-if="!useRegistrationMobile" class="field-block">
        <div class="form-label">
          <span class="required">*</span>
          {{ $t('bindMobile.mobileLabel') }}
        </div>
        <div class="mobile-input-row">
          <el-select v-model="areaCode" class="area-select">
            <el-option
              v-for="item in areaOptions"
              :key="item.key"
              :label="`${item.name} (${item.key})`"
              :value="item.key"
            />
          </el-select>
          <el-input
            v-model="mobileNumber"
            :placeholder="$t('bindMobile.mobilePlaceholder')"
            clearable
          />
        </div>
      </div>

      <div class="field-block">
        <div class="form-label">
          <span class="required">*</span>
          {{ $t('bindMobile.captchaLabel') }}
        </div>
        <div class="captcha-row">
          <el-input
            v-model="captcha"
            :placeholder="$t('bindMobile.captchaPlaceholder')"
            maxlength="8"
          />
          <img
            v-if="captchaUrl"
            :src="captchaUrl"
            class="captcha-img"
            alt="captcha"
            @click="refreshCaptcha"
          />
        </div>
      </div>

      <div class="field-block">
        <div class="form-label">
          <span class="required">*</span>
          {{ $t('bindMobile.smsCodeLabel') }}
        </div>
        <div class="code-row">
          <el-input
            v-model="smsCode"
            :placeholder="$t('bindMobile.smsCodePlaceholder')"
            maxlength="6"
          />
          <el-button
            type="primary"
            :disabled="countdown > 0 || sendingCode"
            @click="sendSmsCode"
          >
            {{ countdown > 0 ? `${countdown}s` : $t('bindMobile.sendCode') }}
          </el-button>
        </div>
      </div>
    </div>
  </CustomDialog>
</template>

<script>
import userApi from '@/apis/module/user';
import CustomDialog from '@/components/CustomDialog.vue';
import { getUUID, validateMobile } from '@/utils';
import { mapState } from 'vuex';

export default {
  name: 'BindMobileDialog',
  components: { CustomDialog },
  props: {
    value: {
      type: Boolean,
      required: true,
    },
  },
  data() {
    return {
      dialogVisible: this.value,
      areaCode: '+86',
      mobileNumber: '',
      useRegistrationMobile: false,
      captchaId: '',
      captchaUrl: '',
      captcha: '',
      smsCode: '',
      countdown: 0,
      countdownTimer: null,
      sendingCode: false,
      switchingSms: false,
    };
  },
  computed: {
    ...mapState({
      userInfo: (state) => state.userInfo || {},
      mobileAreaList: (state) => (state.pubConfig && state.pubConfig.mobileAreaList) || [],
    }),
    areaOptions() {
      if (this.mobileAreaList && this.mobileAreaList.length > 0) {
        return this.mobileAreaList;
      }
      return [{ key: '+86', name: '中国大陆' }];
    },
    smsOtaChecked() {
      return !!(this.userInfo.mobileBound && this.userInfo.smsOtaEnabled === 1);
    },
    targetMobile() {
      if (this.useRegistrationMobile && this.userInfo.registrationMobile) {
        return this.userInfo.registrationMobile;
      }
      return `${this.areaCode}${(this.mobileNumber || '').trim()}`;
    },
  },
  watch: {
    value(val) {
      this.dialogVisible = val;
    },
    dialogVisible(val) {
      this.$emit('input', val);
    },
  },
  beforeDestroy() {
    this.clearTimer();
  },
  methods: {
    handleOpen() {
      this.resetForm();
      this.refreshCaptcha();
      this.refreshUserInfo();
    },
    refreshUserInfo() {
      userApi.getUserInfo(({ data }) => {
        if (data && data.code === 0 && data.data) {
          this.$store.commit('setUserInfo', data.data);
        }
      });
    },
    refreshCaptcha() {
      this.captchaId = getUUID();
      userApi.getCaptcha(this.captchaId, (res) => {
        if (res && res.data) {
          if (this.captchaUrl) {
            URL.revokeObjectURL(this.captchaUrl);
          }
          this.captchaUrl = URL.createObjectURL(res.data);
        }
      });
    },
    sendSmsCode() {
      if (!this.useRegistrationMobile && !validateMobile(this.mobileNumber, this.areaCode)) {
        this.$message.error(this.$t('bindMobile.invalidMobile'));
        return;
      }
      if (!this.captcha.trim()) {
        this.$message.error(this.$t('bindMobile.captchaRequired'));
        return;
      }
      this.sendingCode = true;
      userApi.sendBindMobileCode(
        {
          phone: this.targetMobile,
          captcha: this.captcha.trim(),
          captchaId: this.captchaId,
        },
        ({ data }) => {
          this.sendingCode = false;
          if (data.code === 0) {
            this.$message.success(this.$t('bindMobile.codeSent'));
            this.startCountdown();
          } else {
            this.$message.error(data.msg || this.$t('bindMobile.sendCodeFailed'));
            this.refreshCaptcha();
          }
        },
        (err) => {
          this.sendingCode = false;
          this.$message.error((err && err.msg) || this.$t('bindMobile.sendCodeFailed'));
          this.refreshCaptcha();
        }
      );
    },
    startCountdown() {
      this.clearTimer();
      this.countdown = 60;
      this.countdownTimer = setInterval(() => {
        if (this.countdown > 1) {
          this.countdown -= 1;
        } else {
          this.clearTimer();
        }
      }, 1000);
    },
    clearTimer() {
      if (this.countdownTimer) {
        clearInterval(this.countdownTimer);
        this.countdownTimer = null;
      }
      this.countdown = 0;
    },
    handleSmsOtaChange(val) {
      if (!this.userInfo.mobileBound) {
        return;
      }
      this.switchingSms = true;
      userApi.updateSmsOtaEnabled(
        val ? 1 : 0,
        ({ data }) => {
          this.switchingSms = false;
          if (data.code === 0 && data.data) {
            this.$store.commit('setUserInfo', data.data);
            this.$message.success(
              val ? this.$t('bindMobile.smsOtaEnabled') : this.$t('bindMobile.smsOtaDisabled')
            );
          } else {
            this.$message.error(data.msg || this.$t('message.error'));
          }
        },
        (err) => {
          this.switchingSms = false;
          this.$message.error((err && err.msg) || this.$t('message.error'));
        }
      );
    },
    confirm() {
      if (!this.useRegistrationMobile && !validateMobile(this.mobileNumber, this.areaCode)) {
        this.$message.error(this.$t('bindMobile.invalidMobile'));
        return;
      }
      if (!this.smsCode.trim()) {
        this.$message.error(this.$t('bindMobile.smsCodeRequired'));
        return;
      }
      const onSuccess = ({ data }) => {
        if (data.code === 0 && data.data) {
          this.$store.commit('setUserInfo', data.data);
          this.$message.success(this.$t('bindMobile.bindSuccess'));
          this.dialogVisible = false;
        } else {
          this.$message.error(data.msg || this.$t('bindMobile.bindFailed'));
        }
      };
      const onFail = (err) => {
        this.$message.error((err && err.msg) || this.$t('bindMobile.bindFailed'));
      };

      if (this.useRegistrationMobile) {
        userApi.bindRegistrationMobile({ code: this.smsCode.trim() }, onSuccess, onFail);
      } else {
        userApi.bindMobile(
          { mobile: this.targetMobile, code: this.smsCode.trim() },
          onSuccess,
          onFail
        );
      }
    },
    cancel() {
      this.resetForm();
    },
    resetForm() {
      this.mobileNumber = '';
      this.useRegistrationMobile = false;
      this.captcha = '';
      this.smsCode = '';
    },
  },
};
</script>

<style scoped>
.bind-mobile-form {
  text-align: left;
}
.status-row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 10px;
}
.status-label {
  font-weight: 500;
}
.status-value.bound {
  color: #13ce66;
}
.status-value.unbound {
  color: #909399;
}
.switch-hint {
  font-size: 12px;
  color: #909399;
}
.reg-mobile-row {
  margin-bottom: 12px;
}
.field-block {
  margin-top: 12px;
}
.form-label {
  margin-bottom: 6px;
}
.required {
  color: red;
}
.mobile-input-row,
.captcha-row,
.code-row {
  display: flex;
  gap: 8px;
  align-items: center;
}
.area-select {
  width: 150px;
}
.captcha-img {
  height: 40px;
  cursor: pointer;
  border-radius: 4px;
}
</style>
