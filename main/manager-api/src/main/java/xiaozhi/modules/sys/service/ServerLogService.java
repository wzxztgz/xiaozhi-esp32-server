package xiaozhi.modules.sys.service;

import xiaozhi.modules.sys.vo.ServerLogPageVO;

/**
 * 读取 xiaozhi-server 落盘日志。
 */
public interface ServerLogService {

    /**
     * 按日期区间和关键字查询日志原文。
     *
     * @param startDate yyyy-MM-dd HH:mm，含该分钟
     * @param endDate   yyyy-MM-dd HH:mm，含该分钟
     * @param keyword   可空，大小写不敏感
     * @param page      从 1 开始
     * @param limit     每页条数
     * @param order     desc 为时间倒序，asc 为正序；其他值按倒序
     * @param after    可空，只保留晚于该时间的行，格式 yyyy-MM-dd HH:mm:ss 或带毫秒
     * @param before   可空，只保留不晚于该时间的行
     * @param deviceId 可空，按设备 ID 精确筛选
     */
    ServerLogPageVO query(String startDate, String endDate, String keyword, Integer page, Integer limit, String order,
            String after, String before, String deviceId);
}
