import { getServiceUrl } from '../api';
import RequestService from '../httpRequest';


export default {
    // 用户列表
    getUserList(params, callback, errorCallback) {
        const query = new URLSearchParams({
            page: params.page,
            limit: params.limit
        });
        if (params.username) {
            query.set('username', params.username);
        }
        if (params.mobile) {
            query.set('mobile', params.mobile);
        }
        if (params.userIds) {
            query.set('userIds', params.userIds);
        }
        if (params.accountType !== undefined && params.accountType !== null && params.accountType !== '') {
            query.set('accountType', params.accountType);
        }
        if (params.allowLogin !== undefined && params.allowLogin !== null && params.allowLogin !== '') {
            query.set('allowLogin', params.allowLogin);
        }

        RequestService.sendRequest()
            .url(`${getServiceUrl()}/admin/users?${query.toString()}`)
            .method('GET')
            .success((res) => {
                RequestService.clearRequestTime()
                callback(res)
            })
            .fail(errorCallback)
            .networkFail((err) => {
                if (errorCallback) {
                    errorCallback(err)
                    return
                }
                console.error('请求失败:', err)
                RequestService.reAjaxFun(() => {
                    this.getUserList(params, callback)
                })
            }).send()
    },
    // 修改用户登录权限（allow_login）
    changeUserAllowLogin(allowLogin, userIds, callback) {
        RequestService.sendRequest()
            .url(`${getServiceUrl()}/admin/users/changeAllowLogin/${allowLogin}`)
            .method('PUT')
            .data(userIds)
            .success((res) => {
                RequestService.clearRequestTime()
                callback(res)
            })
            .networkFail((err) => {
                console.error('修改登录权限失败:', err)
                RequestService.reAjaxFun(() => {
                    this.changeUserAllowLogin(allowLogin, userIds, callback)
                })
            }).send()
    },
    // 删除用户
    deleteUser(id, callback) {
        RequestService.sendRequest()
            .url(`${getServiceUrl()}/admin/users/${id}`)
            .method('DELETE')
            .success((res) => {
                RequestService.clearRequestTime()
                callback(res)
            })
            .networkFail((err) => {
                console.error('删除失败:', err)
                RequestService.reAjaxFun(() => {
                    this.deleteUser(id, callback)
                })
            }).send()
    },
    // 超级管理员创建用户并指定角色
    createUser(data, callback) {
        RequestService.sendRequest()
            .url(`${getServiceUrl()}/admin/users`)
            .method('POST')
            .data(data)
            .success((res) => {
                RequestService.clearRequestTime()
                callback(res)
            })
            .networkFail((err) => {
                console.error('创建用户失败:', err)
                RequestService.reAjaxFun(() => {
                    this.createUser(data, callback)
                })
            }).send()
    },
    // 修改用户角色（可多选，权限取并集；空数组为普通用户）
    changeUserRole(id, roleTypes, callback) {
        RequestService.sendRequest()
            .url(`${getServiceUrl()}/admin/users/${id}/role`)
            .method('PUT')
            .data({ roleTypes })
            .success((res) => {
                RequestService.clearRequestTime()
                callback(res)
            })
            .networkFail((err) => {
                console.error('修改角色失败:', err)
                RequestService.reAjaxFun(() => {
                    this.changeUserRole(id, roleTypes, callback)
                })
            }).send()
    },
    // 按日期和关键字查询 xiaozhi-server 日志
    getServerLog(params, callback, failCallback) {
        const queryParams = new URLSearchParams({
            startDate: params.startDate,
            endDate: params.endDate,
            page: params.page,
            limit: params.limit,
        });
        if (params.keyword) {
            queryParams.set('keyword', params.keyword);
        }
        if (params.deviceId) {
            queryParams.set('deviceId', params.deviceId);
        }
        if (params.order) {
            queryParams.set('order', params.order);
        }
        if (params.after) {
            queryParams.set('after', params.after);
        }
        if (params.before) {
            queryParams.set('before', params.before);
        }
        RequestService.sendRequest()
            .url(`${getServiceUrl()}/admin/server-log?${queryParams.toString()}`)
            .method('GET')
            .success((res) => {
                RequestService.clearRequestTime()
                callback(res)
            })
            .fail((err) => {
                RequestService.clearRequestTime()
                if (failCallback) {
                    failCallback(err)
                }
            })
            .networkFail((err) => {
                console.error('查询日志失败:', err)
                RequestService.reAjaxFun(() => {
                    this.getServerLog(params, callback, failCallback)
                })
            }).send()
    },
    // 重置用户密码
    resetUserPassword(id, callback) {
        RequestService.sendRequest()
            .url(`${getServiceUrl()}/admin/users/${id}`)
            .method('PUT')
            .success((res) => {
                RequestService.clearRequestTime()
                callback(res)
            })
            .networkFail((err) => {
                console.error('重置密码失败:', err)
                RequestService.reAjaxFun(() => {
                    this.resetUserPassword(id, callback)
                })
            }).send()
    },
    getCommonPrompt() {
        return this.requestCommonPrompt('GET')
    },
    saveCommonPrompt(settings) {
        return this.requestCommonPrompt('PUT', settings)
    },
    requestCommonPrompt(method, settings) {
        return new Promise((resolve, reject) => {
            const request = RequestService.sendRequest()
                .url(`${getServiceUrl()}/admin/params/common-prompt/settings`)
                .method(method)
                .success(res => resolve(res.data.data))
                .fail(reject)
                .networkFail(reject)
            if (method === 'PUT') {
                request.data(settings)
            }
            request.send()
        })
    },
    // 获取参数列表
    getParamsList(params, callback) {
        const queryParams = new URLSearchParams({
            page: params.page,
            limit: params.limit,
            paramCode: params.paramCode || ''
        }).toString();

        RequestService.sendRequest()
            .url(`${getServiceUrl()}/admin/params/page?${queryParams}`)
            .method('GET')
            .success((res) => {
                RequestService.clearRequestTime()
                callback(res)
            })
            .networkFail((err) => {
                console.error('获取参数列表失败:', err)
                RequestService.reAjaxFun(() => {
                    this.getParamsList(params, callback)
                })
            }).send()
    },
    // 保存
    addParam(data, callback, failCallback) {
        RequestService.sendRequest()
            .url(`${getServiceUrl()}/admin/params`)
            .method('POST')
            .data(data)
            .success((res) => {
                RequestService.clearRequestTime()
                callback(res)
            })
            .fail((err) => {
                RequestService.clearRequestTime()
                failCallback(err)
            })
            .networkFail((err) => {
                console.error('添加参数失败:', err)
                RequestService.reAjaxFun(() => {
                    this.addParam(data, callback)
                })
            }).send()
    },
    // 修改
    updateParam(data, callback, failCallback) {
        RequestService.sendRequest()
            .url(`${getServiceUrl()}/admin/params`)
            .method('PUT')
            .data(data)
            .success((res) => {
                RequestService.clearRequestTime()
                callback(res)
            })
            .fail((err) => {
                RequestService.clearRequestTime()
                failCallback(err)
            })
            .networkFail((err) => {
                console.error('更新参数失败:', err)
                RequestService.reAjaxFun(() => {
                    this.updateParam(data, callback)
                })
            }).send()
    },
    // 删除
    deleteParam(ids, callback) {
        RequestService.sendRequest()
            .url(`${getServiceUrl()}/admin/params/delete`)
            .method('POST')
            .data(ids)
            .success((res) => {
                RequestService.clearRequestTime()
                callback(res);
            })
            .networkFail((err) => {
                console.error('删除参数失败:', err)
                RequestService.reAjaxFun(() => {
                    this.deleteParam(ids, callback)
                })
            }).send()
    },
    // 获取ws服务端列表
    getWsServerList(params, callback) {
        RequestService.sendRequest()
            .url(`${getServiceUrl()}/admin/server/server-list`)
            .method('GET')
            .success((res) => {
                RequestService.clearRequestTime()
                callback(res)
            })
            .networkFail((err) => {
                console.error('获取ws服务端列表失败:', err)
                RequestService.reAjaxFun(() => {
                    this.getWsServerList(params, callback)
                })
            }).send();
    },
    // 发送ws服务器动作指令
    sendWsServerAction(data, callback) {
        RequestService.sendRequest()
            .url(`${getServiceUrl()}/admin/server/emit-action`)
            .method('POST')
            .data(data)
            .success((res) => {
                RequestService.clearRequestTime()
                callback(res)
            })
            .networkFail((err) => {
                RequestService.reAjaxFun(() => {
                    this.sendWsServerAction(data, callback)
                })
            }).send();
    }

}
