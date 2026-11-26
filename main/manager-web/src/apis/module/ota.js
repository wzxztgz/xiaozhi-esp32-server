import { getServiceUrl } from '../api';
import RequestService from '../httpRequest';

export default {
    // 分页查询OTA固件信息
    getOtaList(params, callback) {
        RequestService.sendRequest()
            .url(`${getServiceUrl()}/otaMag`)
            .method('GET')
            .data(params)
            .success((res) => {
                RequestService.clearRequestTime();
                callback(res);
            })
            .networkFail((err) => {
                console.error('获取OTA固件列表失败:', err);
                RequestService.reAjaxFun(() => {
                    this.getOtaList(params, callback);
                });
            }).send();
    },
    // 获取单个OTA固件信息
    getOtaInfo(id, callback) {
        RequestService.sendRequest()
            .url(`${getServiceUrl()}/otaMag/${id}`)
            .method('GET')
            .success((res) => {
                RequestService.clearRequestTime();
                callback(res);
            })
            .networkFail((err) => {
                console.error('获取OTA固件信息失败:', err);
                RequestService.reAjaxFun(() => {
                    this.getOtaInfo(id, callback);
                });
            }).send();
    },
    // 保存OTA固件信息
    saveOta(entity, callback) {
        RequestService.sendRequest()
            .url(`${getServiceUrl()}/otaMag`)
            .method('POST')
            .data(entity)
            .success((res) => {
                RequestService.clearRequestTime();
                callback(res);
            })
            .networkFail((err) => {
                console.error('保存OTA固件信息失败:', err);
                RequestService.reAjaxFun(() => {
                    this.saveOta(entity, callback);
                });
            }).send();
    },
    // 更新OTA固件信息
    updateOta(id, entity, callback) {
        RequestService.sendRequest()
            .url(`${getServiceUrl()}/otaMag/${id}`)
            .method('PUT')
            .data(entity)
            .success((res) => {
                RequestService.clearRequestTime();
                callback(res);
            })
            .networkFail((err) => {
                console.error('更新OTA固件信息失败:', err);
                RequestService.reAjaxFun(() => {
                    this.updateOta(id, entity, callback);
                });
            }).send();
    },
    // 删除OTA固件
    deleteOta(id, callback) {
        RequestService.sendRequest()
            .url(`${getServiceUrl()}/otaMag/${id}`)
            .method('DELETE')
            .success((res) => {
                RequestService.clearRequestTime();
                callback(res);
            })
            .networkFail((err) => {
                console.error('删除OTA固件失败:', err);
                RequestService.reAjaxFun(() => {
                    this.deleteOta(id, callback);
                });
            }).send();
    },
    // 上传固件文件
    uploadFirmware(file, callback) {
        const formData = new FormData();
        formData.append('file', file);
        RequestService.sendRequest()
            .url(`${getServiceUrl()}/otaMag/upload`)
            .method('POST')
            .data(formData)
            .success((res) => {
                RequestService.clearRequestTime();
                callback(res);
            })
            .networkFail((err) => {
                console.error('上传固件文件失败:', err);
                RequestService.reAjaxFun(() => {
                    this.uploadFirmware(file, callback);
                });
            }).send();
    },
    // 获取固件下载链接
    getDownloadUrl(id, callback) {
        RequestService.sendRequest()
            .url(`${getServiceUrl()}/otaMag/getDownloadUrl/${id}`)
            .method('GET')
            .success((res) => {
                RequestService.clearRequestTime();
                callback(res);
            })
            .networkFail((err) => {
                console.error('获取下载链接失败:', err);
                RequestService.reAjaxFun(() => {
                    this.getDownloadUrl(id, callback);
                });
            }).send();
    },
    // 分页查询 OTA 固件发布单
    getReleaseList(params, callback, failCallback) {
        RequestService.sendRequest()
            .url(`${getServiceUrl()}/otaMag/releases`)
            .method('GET')
            .data(params)
            .success((res) => {
                RequestService.clearRequestTime();
                callback(res);
            })
            .fail((err) => {
                RequestService.clearRequestTime();
                if (failCallback) {
                    failCallback(err);
                }
            })
            .networkFail((err) => {
                console.error('获取OTA发布单列表失败:', err);
                RequestService.reAjaxFun(() => {
                    this.getReleaseList(params, callback, failCallback);
                });
            }).send();
    },
    // 获取 OTA 发布单详情
    getReleaseInfo(id, callback, failCallback) {
        RequestService.sendRequest()
            .url(`${getServiceUrl()}/otaMag/releases/${id}`)
            .method('GET')
            .success((res) => {
                RequestService.clearRequestTime();
                callback(res);
            })
            .fail((err) => {
                RequestService.clearRequestTime();
                if (failCallback) {
                    failCallback(err);
                }
            })
            .networkFail((err) => {
                console.error('获取OTA发布单详情失败:', err);
                RequestService.reAjaxFun(() => {
                    this.getReleaseInfo(id, callback, failCallback);
                });
            }).send();
    },
    // 紧急上传创建草稿发布单
    createRelease(payload, callback, failCallback) {
        RequestService.sendRequest()
            .url(`${getServiceUrl()}/otaMag/releases`)
            .method('POST')
            .data(payload)
            .success((res) => {
                RequestService.clearRequestTime();
                callback(res);
            })
            .fail((err) => {
                RequestService.clearRequestTime();
                if (failCallback) {
                    failCallback(err);
                }
            })
            .networkFail((err) => {
                console.error('创建OTA发布草稿失败:', err);
                RequestService.reAjaxFun(() => {
                    this.createRelease(payload, callback, failCallback);
                });
            }).send();
    },
    // 更新 OTA 发布单名称与备注
    updateRelease(id, payload, callback, failCallback) {
        RequestService.sendRequest()
            .url(`${getServiceUrl()}/otaMag/releases/${id}`)
            .method('PUT')
            .data(payload)
            .success((res) => {
                RequestService.clearRequestTime();
                callback(res);
            })
            .fail((err) => {
                RequestService.clearRequestTime();
                if (failCallback) {
                    failCallback(err);
                }
            })
            .networkFail((err) => {
                console.error('更新OTA发布单失败:', err);
                RequestService.reAjaxFun(() => {
                    this.updateRelease(id, payload, callback, failCallback);
                });
            }).send();
    },
    // 从上游清单同步固件生成草稿
    syncUpstream(callback, failCallback) {
        RequestService.sendRequest()
            .url(`${getServiceUrl()}/otaMag/releases/sync`)
            .method('POST')
            .data({})
            .success((res) => {
                RequestService.clearRequestTime();
                callback(res);
            })
            .fail((err) => {
                RequestService.clearRequestTime();
                if (failCallback) {
                    failCallback(err);
                }
            })
            .networkFail((err) => {
                console.error('同步上游固件清单失败:', err);
                if (failCallback) {
                    failCallback(err);
                }
            }).send();
    },
    // 投放发布单
    publishRelease(id, payload, callback, failCallback) {
        RequestService.sendRequest()
            .url(`${getServiceUrl()}/otaMag/releases/${id}/publish`)
            .method('POST')
            .data(payload || {})
            .success((res) => {
                RequestService.clearRequestTime();
                callback(res);
            })
            .fail((err) => {
                RequestService.clearRequestTime();
                if (failCallback) {
                    failCallback(err);
                }
            })
            .networkFail((err) => {
                console.error('投放OTA发布单失败:', err);
                if (failCallback) {
                    failCallback(err);
                }
            }).send();
    },
    // 暂停发布单
    pauseRelease(id, callback, failCallback) {
        RequestService.sendRequest()
            .url(`${getServiceUrl()}/otaMag/releases/${id}/pause`)
            .method('POST')
            .data({})
            .success((res) => {
                RequestService.clearRequestTime();
                callback(res);
            })
            .fail((err) => {
                RequestService.clearRequestTime();
                if (failCallback) {
                    failCallback(err);
                }
            })
            .networkFail((err) => {
                console.error('暂停OTA发布单失败:', err);
                if (failCallback) {
                    failCallback(err);
                }
            }).send();
    },
    // 结束发布单
    endRelease(id, callback, failCallback) {
        RequestService.sendRequest()
            .url(`${getServiceUrl()}/otaMag/releases/${id}/end`)
            .method('POST')
            .data({})
            .success((res) => {
                RequestService.clearRequestTime();
                callback(res);
            })
            .fail((err) => {
                RequestService.clearRequestTime();
                if (failCallback) {
                    failCallback(err);
                }
            })
            .networkFail((err) => {
                console.error('结束OTA发布单失败:', err);
                if (failCallback) {
                    failCallback(err);
                }
            }).send();
    },
    // 按账号查询发布单升级进度
    getReleaseProgress(id, callback, failCallback) {
        RequestService.sendRequest()
            .url(`${getServiceUrl()}/otaMag/releases/${id}/progress`)
            .method('GET')
            .success((res) => {
                RequestService.clearRequestTime();
                callback(res);
            })
            .fail((err) => {
                RequestService.clearRequestTime();
                if (failCallback) {
                    failCallback(err);
                }
            })
            .networkFail((err) => {
                console.error('获取OTA升级进度失败:', err);
                if (failCallback) {
                    failCallback(err);
                }
            }).send();
    },
    // 获取发布单临时下载凭证
    getReleaseDownloadUrl(id, callback, failCallback) {
        RequestService.sendRequest()
            .url(`${getServiceUrl()}/otaMag/releases/${id}/download-url`)
            .method('GET')
            .success((res) => {
                RequestService.clearRequestTime();
                callback(res);
            })
            .fail((err) => {
                RequestService.clearRequestTime();
                if (failCallback) {
                    failCallback(err);
                }
            })
            .networkFail((err) => {
                console.error('获取发布单下载链接失败:', err);
                if (failCallback) {
                    failCallback(err);
                }
            }).send();
    }
}