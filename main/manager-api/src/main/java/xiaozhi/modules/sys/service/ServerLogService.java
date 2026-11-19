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
     */
    ServerLogPageVO query(String startDate, String endDate, String keyword, Integer page, Integer limit);
}
