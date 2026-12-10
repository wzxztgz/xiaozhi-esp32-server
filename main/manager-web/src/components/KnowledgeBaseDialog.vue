<template>
  <CustomDialog :title="title" :visible.sync="dialogVisible" width="640px" class="knowledge-base-dialog" @close="handleClose" @confirm="handleSubmit">
    <el-form ref="knowledgeBaseForm" :model="form" :rules="rules" label-width="140px" size="medium">
      <el-form-item :label="$t('knowledgeBaseDialog.name')" prop="name">
        <el-input v-model="form.name" :placeholder="$t('knowledgeBaseDialog.namePlaceholder')" clearable></el-input>
      </el-form-item>
      <el-form-item :label="$t('knowledgeBaseDialog.description')" prop="description">
        <el-input v-model="form.description" :placeholder="$t('knowledgeBaseDialog.descriptionPlaceholder')"
          type="textarea" :rows="4" maxlength="300" show-word-limit></el-input>
      </el-form-item>
      <el-form-item :label="$t('knowledgeBaseDialog.ragModel')" prop="ragModelId">
        <el-select v-model="form.ragModelId" :placeholder="$t('knowledgeBaseDialog.ragModelPlaceholder')" clearable
          filterable style="width: 100%" @focus="loadRAGModels">
          <el-option v-for="model in ragModels" :key="model.id" :label="model.modelName" :value="model.id">
          </el-option>
        </el-select>
      </el-form-item>
      <el-form-item :label="$t('knowledgeBaseDialog.embeddingModel')">
        <el-select v-model="form.embeddingModel" filterable allow-create default-first-option clearable
          :placeholder="$t('knowledgeBaseDialog.embeddingModelPlaceholder')" style="width: 100%"
          @change="onEmbeddingChange">
          <el-option v-for="item in embeddingChoices" :key="item" :label="item" :value="item">
          </el-option>
        </el-select>
        <div class="form-tip">{{ $t('knowledgeBaseDialog.embeddingModelHint') }}</div>
      </el-form-item>
      <el-form-item :label="$t('knowledgeBaseDialog.similarityThreshold')">
        <el-input-number v-model="form.similarityThreshold" :min="0" :max="1" :step="0.01" :precision="2"
          controls-position="right" style="width: 100%"></el-input-number>
      </el-form-item>
      <el-form-item :label="$t('knowledgeBaseDialog.vectorSimilarityWeight')">
        <el-input-number v-model="form.vectorSimilarityWeight" :min="0" :max="1" :step="0.01" :precision="2"
          controls-position="right" style="width: 100%"></el-input-number>
      </el-form-item>
      <el-form-item :label="$t('knowledgeBaseDialog.topK')">
        <el-input-number v-model="form.topK" :min="1" :max="2048" :step="1" :precision="0"
          controls-position="right" style="width: 100%"></el-input-number>
        <div class="form-tip">{{ $t('knowledgeBaseDialog.retrievalParamsHint') }}</div>
      </el-form-item>
    </el-form>
  </CustomDialog>
</template>

<script>
import Api from "@/apis/api";
import CustomDialog from "./CustomDialog.vue";

export default {
  name: "KnowledgeBaseDialog",
  props: {
    title: {
      type: String,
      default: ""
    },
    visible: {
      type: Boolean,
      default: false
    },
    form: {
      type: Object,
      default: () => ({
        id: null,
        datasetId: null,
        ragModelId: null,
        similarityThreshold: 0.2,
        vectorSimilarityWeight: 0.3,
        topK: 1024,
        name: "",
        description: ""
      })
    }
  },
  data() {
    return {
      dialogVisible: this.visible,
      ragModels: [],
      embeddingTouched: false,
      applyingDefaultEmbedding: false,
      rules: {
        name: [
          {
            required: true,
            message: this.$t("knowledgeBaseDialog.nameRequired"),
            trigger: "blur"
          },
          {
            min: 1,
            max: 50,
            message: this.$t("knowledgeBaseDialog.nameLength"),
            trigger: "blur"
          },
          {
            pattern: /^[\u4e00-\u9fa5a-zA-Z0-9\s-_]+$/,
            message: this.$t("knowledgeBaseDialog.namePattern"),
            trigger: "blur"
          }
        ],
        description: [
          {
            required: true,
            message: this.$t("knowledgeBaseDialog.descriptionRequired"),
            trigger: "blur"
          },
          {
            max: 300,
            message: this.$t("knowledgeBaseDialog.descriptionLength"),
            trigger: "blur"
          }
        ],
        ragModelId: [
          {
            required: true,
            message: this.$t("knowledgeBaseDialog.ragModelRequired"),
            trigger: "change"
          }
        ]
      }
    };
  },
  components: {
    CustomDialog
  },
  computed: {
    embeddingChoices() {
      const values = [
        "text-embedding-v4@Tongyi-Qianwen",
        this.configuredEmbedding(),
        this.form && this.form.embeddingModel
      ];
      return values
        .map((item) => this.qualifyEmbedding(item))
        .filter((item, index, list) => item && list.indexOf(item) === index);
    }
  },
  watch: {
    visible(val) {
      this.dialogVisible = val;
      if (val) {
        this.embeddingTouched = false;
        // 对话框显示时加载RAG模型列表
        this.loadRAGModels();

        // 如果是新增知识库且没有设置ragModelId，则默认选择第一个RAG模型
        if (!this.form.id && !this.form.ragModelId && this.ragModels.length > 0) {
          this.$set(this.form, 'ragModelId', this.ragModels[0].id);
        }
        this.applyDefaultEmbedding();

        if (this.$refs.knowledgeBaseForm) {
          this.$refs.knowledgeBaseForm.clearValidate();
        }
      }
    },
    // 监听RAG模型列表变化，确保新增时能正确设置默认值
    ragModels(newModels) {
      if (newModels.length > 0) {
        // 如果是新增知识库且没有设置ragModelId，则默认选择第一个RAG模型
        if (!this.form.id && !this.form.ragModelId) {
          this.$set(this.form, 'ragModelId', newModels[0].id);
        }
        this.applyDefaultEmbedding();
      }
    },
    "form.ragModelId"() {
      this.applyDefaultEmbedding();
    }
  },
  methods: {
    handleClose() {
      // 不重置表单字段，以便在编辑时能保留之前的选择
      // 只在对话框关闭时重置验证状态
      if (this.$refs.knowledgeBaseForm) {
        this.$refs.knowledgeBaseForm.clearValidate();
      }
      this.dialogVisible = false;
      this.$emit("update:visible", false);
    },
    handleSubmit() {
      console.log('KnowledgeBaseDialog handleSubmit called');
      this.$refs.knowledgeBaseForm.validate(valid => {
        console.log('Form validation result:', valid);
        if (valid) {
          console.log('Emitting submit event with form:', this.form);
          this.$emit("submit", {
            ...this.form
          });
        }
      });
    },
    configuredEmbedding() {
      const model = this.ragModels.find((item) => item.id === this.form.ragModelId);
      const config = model && model.configJson;
      if (!config) {
        return "";
      }
      const value = config.embedding_model || config.embeddingModel;
      return this.qualifyEmbedding(value ? String(value).trim() : "");
    },
    qualifyEmbedding(value) {
      if (!value) {
        return "";
      }
      const trimmed = String(value).trim();
      if (trimmed.includes("@")) {
        return trimmed;
      }
      const providers = {
        "text-embedding-v2": "Tongyi-Qianwen",
        "text-embedding-v3": "Tongyi-Qianwen",
        "text-embedding-v4": "Tongyi-Qianwen",
        "text-embedding-3-small": "OpenAI",
        "text-embedding-3-large": "OpenAI",
        "text-embedding-ada-002": "OpenAI"
      };
      if (providers[trimmed]) {
        return `${trimmed}@${providers[trimmed]}`;
      }
      if (trimmed.startsWith("BAAI/")) {
        return `${trimmed}@BAAI`;
      }
      return trimmed;
    },
    applyDefaultEmbedding() {
      if (!this.dialogVisible || this.form.id || this.embeddingTouched) {
        return;
      }
      const next = this.configuredEmbedding() || "text-embedding-v4@Tongyi-Qianwen";
      if (this.form.embeddingModel === next) {
        return;
      }
      this.applyingDefaultEmbedding = true;
      this.$set(this.form, "embeddingModel", next);
      this.$nextTick(() => {
        this.applyingDefaultEmbedding = false;
      });
    },
    onEmbeddingChange(value) {
      if (this.applyingDefaultEmbedding) {
        return;
      }
      this.embeddingTouched = true;
      const qualified = this.qualifyEmbedding(value);
      if (qualified && qualified !== value) {
        this.$set(this.form, "embeddingModel", qualified);
      }
    },
    loadRAGModels() {
      if (this.ragModels.length > 0) {
        return; // 已经加载过，避免重复加载
      }

      console.log('开始加载RAG模型列表');
      Api.model.getRAGModels((res) => {
        console.log('RAG模型列表响应:', res);
        if (res.data && res.data.code === 0) {
          this.ragModels = res.data.data || [];
          console.log('RAG模型列表加载成功，共', this.ragModels.length, '个模型');

          // 如果是新增知识库且没有设置ragModelId，则默认选择第一个RAG模型
          if (!this.form.id && !this.form.ragModelId && this.ragModels.length > 0) {
            this.$set(this.form, 'ragModelId', this.ragModels[0].id);
            console.log('已设置默认RAG模型:', this.ragModels[0].id);
          }
          this.applyDefaultEmbedding();
        } else {
          console.error('获取RAG模型列表失败:', res.data?.msg);
          this.$message.error(this.$t('knowledgeBaseDialog.loadRAGModelsFailed'));
        }
      });
    }
  }
};
</script>

<style lang="scss" scoped>
.knowledge-base-dialog {
  ::v-deep .el-dialog {
    border-radius: 20px;
    overflow: hidden;
  }

  ::v-deep .el-dialog__body {
    padding: 20px 30px;
  }

  ::v-deep .el-form-item {
    margin-bottom: 20px;
  }

  ::v-deep .el-form-item__label {
    font-weight: 500;
    color: #34495e;
    font-size: 14px;
  }

  ::v-deep .el-input {
    .el-input__inner {
      height: 36px;
      font-size: 14px;
      border-radius: 4px;
      border: 1px solid #ddd;
      transition: all 0.3s ease;

      &:focus {
        border-color: #5f70f3;
        box-shadow: 0 0 0 2px rgba(95, 112, 243, 0.2);
      }
    }
  }

  ::v-deep .el-textarea {
    .el-textarea__inner {
      font-size: 14px;
      border-radius: 4px;
      border: 1px solid #ddd;
      transition: all 0.3s ease;

      &:focus {
        border-color: #5f70f3;
        box-shadow: 0 0 0 2px rgba(95, 112, 243, 0.2);
      }
    }
  }

  ::v-deep .el-select {
    .el-input__inner {
      height: 36px;
      font-size: 14px;
      border-radius: 4px;
      border: 1px solid #ddd;
      transition: all 0.3s ease;

      &:focus {
        border-color: #5f70f3;
        box-shadow: 0 0 0 2px rgba(95, 112, 243, 0.2);
      }
    }
  }

  .dialog-footer {
    display: flex;
    justify-content: flex-end;
    gap: 10px;
  }

  .form-tip {
    margin-top: 6px;
    color: #909399;
    font-size: 12px;
    line-height: 1.5;
  }
}
</style>