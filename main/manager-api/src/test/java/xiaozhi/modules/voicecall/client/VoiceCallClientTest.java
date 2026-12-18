package xiaozhi.modules.voicecall.client;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpHeaders;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.util.List;
import java.util.Map;

import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.mockito.ArgumentCaptor;

import com.fasterxml.jackson.databind.ObjectMapper;

import xiaozhi.modules.sys.service.SysParamsService;

class VoiceCallClientTest {

    @ParameterizedTest
    @CsvSource({
            "ftp://calls.example.com, backend-token",
            "https://calls.example.com/v1/voice-calls, backend-token",
            "https://calls.example.com, ''"
    })
    void rejectsInvalidConfigurationWithoutSendingTheRequest(String baseUrl, String token) {
        SysParamsService params = mock(SysParamsService.class);
        when(params.getValue("voice_call.base_url", true)).thenReturn(baseUrl);
        when(params.getValue("voice_call.token", true)).thenReturn(token);
        HttpClient transport = mock(HttpClient.class);

        VoiceCallClient client = new VoiceCallClient(params, new ObjectMapper(), transport);
        assertEquals("CONFIG_ERROR", createCall(client).code());
        verifyNoInteractions(transport);
    }

    @ParameterizedTest
    @CsvSource({"401, UNAUTHORIZED", "403, UNAUTHORIZED", "404, UPSTREAM_NOT_FOUND"})
    @SuppressWarnings("unchecked")
    void classifiesGatewayRejectionsWithoutTheVoiceCallEnvelope(int status, String code) throws Exception {
        SysParamsService params = mock(SysParamsService.class);
        when(params.getValue("voice_call.base_url", true)).thenReturn("https://calls.example.com");
        when(params.getValue("voice_call.token", true)).thenReturn("backend-token");
        HttpClient transport = mock(HttpClient.class);
        HttpResponse<String> error = mock(HttpResponse.class);
        when(error.statusCode()).thenReturn(status);
        when(error.body()).thenReturn("<html>gateway error</html>");
        when(transport.<String>send(any(), any())).thenReturn(error);

        VoiceCallClient client = new VoiceCallClient(params, new ObjectMapper(), transport);
        assertEquals(code, createCall(client).code());
        verify(transport).send(any(), any());
    }

    @ParameterizedTest
    @CsvSource({
            "https://calls.example.com/, https://calls.example.com/v1/voice-calls",
            "http://192.168.1.20:8080, http://192.168.1.20:8080/v1/voice-calls"
    })
    @SuppressWarnings("unchecked")
    void retriesUncertainSubmissionWithSameRequestAndBearerCredential(String baseUrl, String callUrl)
            throws Exception {
        SysParamsService params = mock(SysParamsService.class);
        when(params.getValue("voice_call.base_url", true)).thenReturn(baseUrl);
        when(params.getValue("voice_call.token", true)).thenReturn("test-only-token");

        HttpClient transport = mock(HttpClient.class);
        HttpResponse<String> uncertain = mock(HttpResponse.class);
        when(uncertain.statusCode()).thenReturn(503);
        when(uncertain.headers()).thenReturn(HttpHeaders.of(Map.of(), (name, value) -> true));
        when(uncertain.body()).thenReturn("""
                {"version":"1.0.0","request_id":"call-a","code":"COMMIT_UNCERTAIN","message":"","data":null}
                """);
        HttpResponse<String> accepted = mock(HttpResponse.class);
        when(accepted.statusCode()).thenReturn(200);
        when(accepted.body()).thenReturn("""
                {"version":"1.0.0","request_id":"call-a","code":"OK","message":"",
                 "data":{"call_id":"accepted-a","state":"ringing","expires_at":"2026-12-14T11:00:30+08:00",
                         "results":[]}}
                """);
        when(transport.<String>send(any(), any())).thenReturn(uncertain, accepted);

        VoiceCallClient client = new VoiceCallClient(params, new ObjectMapper(), transport);
        VoiceCallClient.CallResponse result = createCall(client);
        assertEquals("OK", result.code());
        assertEquals("accepted-a", result.data().path("call_id").asText());

        ArgumentCaptor<HttpRequest> requests = ArgumentCaptor.forClass(HttpRequest.class);
        verify(transport, times(2)).send(requests.capture(), any());
        HttpRequest first = requests.getAllValues().get(0);
        HttpRequest retry = requests.getAllValues().get(1);
        assertEquals(URI.create(callUrl), first.uri());
        assertEquals("POST", first.method());
        assertEquals("Bearer test-only-token", first.headers().firstValue("Authorization").orElseThrow());
        assertSame(first.bodyPublisher().orElseThrow(), retry.bodyPublisher().orElseThrow());
    }

    private static VoiceCallClient.CallResponse createCall(VoiceCallClient client) {
        return client.createCall("call-a", "direct", "10", "02:00:00:00:00:01", "小星",
                List.of(Map.of("account_id", "20", "mac", "02:00:00:00:00:02", "nickname", "小蓝")));
    }
}
