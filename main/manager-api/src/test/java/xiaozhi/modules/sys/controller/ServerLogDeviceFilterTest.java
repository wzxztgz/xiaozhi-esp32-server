package xiaozhi.modules.sys.controller;

import static org.hamcrest.Matchers.contains;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;

import xiaozhi.modules.sys.service.SysParamsService;
import xiaozhi.modules.sys.service.impl.ServerLogServiceImpl;

class ServerLogDeviceFilterTest {
    @TempDir
    Path logDir;

    @Test
    void filtersByExactDeviceBeforePagingAndCombinesWithKeyword() throws Exception {
        String first = "2026-11-27 15:00:01.000 - INFO - [device_id=AA:BB:CC:DD:EE:01] ASR first";
        String second = "2026-11-27 15:00:03.000 - INFO - [device_id=aa:bb:cc:dd:ee:01] ASR second";
        String legacy = "2026-11-27 15:00:04.000 - INFO - 定位 device_id=aa:bb:cc:dd:ee:01";
        Files.write(logDir.resolve("server.log"), List.of(
                first,
                "2026-11-27 15:00:02.000 - INFO - [device_id=aa:bb:cc:dd:ee:010] ASR other",
                second,
                legacy,
                "2026-11-27 15:00:05.000 - INFO - ASR untagged"));
        SysParamsService params = mock(SysParamsService.class);
        when(params.getValue("server.log_dir", false)).thenReturn(logDir.toString());
        var mvc = MockMvcBuilders.standaloneSetup(new ServerLogController(new ServerLogServiceImpl(params))).build();

        mvc.perform(get("/admin/server-log").param("startDate", "2026-11-27").param("endDate", "2026-11-27")
                .param("deviceId", "  aa:bb:cc:dd:ee:01  ").param("keyword", "asr")
                .param("limit", "1").param("page", "2"))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.total").value(2))
                .andExpect(jsonPath("$.data.list", contains(first)));

        mvc.perform(get("/admin/server-log").param("startDate", "2026-11-27").param("endDate", "2026-11-27")
                .param("deviceId", "aa:bb:cc:dd:ee:01").param("order", "asc").param("after", "2026-11-27 15:00:01"))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.list", contains(second, legacy)));

        mvc.perform(get("/admin/server-log").param("startDate", "2026-11-27").param("endDate", "2026-11-27"))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.total").value(5));
    }
}
