package com.example.chatapp;

import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.patch;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.content;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import com.example.chatapp.controller.ConversationController;
import com.example.chatapp.controller.GlobalExceptionHandler;
import com.example.chatapp.controller.dto.ConversationSummary;
import com.example.chatapp.controller.dto.MessageView;
import com.example.chatapp.persistence.ConversationService;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.Mock;
import org.mockito.MockitoAnnotations;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import org.springframework.validation.beanvalidation.LocalValidatorFactoryBean;
import tools.jackson.databind.ObjectMapper;

class ConversationControllerTest {

  @Mock private ConversationService conversationService;
  private MockMvc mockMvc;
  private LocalValidatorFactoryBean validator;
  private final ObjectMapper mapper = new ObjectMapper();

  @BeforeEach
  void setUp() {
    MockitoAnnotations.openMocks(this);
    validator = new LocalValidatorFactoryBean();
    validator.afterPropertiesSet();
    mockMvc =
        MockMvcBuilders.standaloneSetup(new ConversationController(conversationService))
            .setControllerAdvice(new GlobalExceptionHandler())
            .setValidator(validator)
            .build();
  }

  @AfterEach
  void closeValidator() {
    validator.close();
  }

  @Test
  void rename_acceptsTrimmedCodePointBoundaries() throws Exception {
    for (String title :
        List.of(
            "x",
            "New Name",
            "a".repeat(120),
            " \t\r\nx ",
            " \t" + "a".repeat(120) + "\r\n",
            "😀".repeat(120),
            " \t" + "😀".repeat(120) + "\r\n",
            "e\u0301".repeat(60),
            "\u2003" + "a".repeat(118) + "\u2003")) {
      reset(conversationService);
      when(conversationService.rename("c1", title))
          .thenReturn(
              Optional.of(
                  new ConversationSummary(
                      "c1", title.trim(), "ollama", "m1", Instant.EPOCH, null, null, List.of())));
      mockMvc
          .perform(
              patch("/api/conversations/c1")
                  .contentType("application/json")
                  .content(mapper.writeValueAsString(Map.of("title", title))))
          .andExpect(status().isOk())
          .andExpect(jsonPath("$.id").value("c1"))
          .andExpect(jsonPath("$.title").value(title.trim()));
      verify(conversationService).rename("c1", title);
      verifyNoMoreInteractions(conversationService);
    }
  }

  @Test
  void rename_rejectsInvalidTitlesBeforeServiceInvocation() throws Exception {
    for (String title :
        List.of(
            "a".repeat(121),
            " \t" + "a".repeat(121) + "\r\n",
            "😀".repeat(121),
            "e\u0301".repeat(60) + "a",
            "\u2003" + "a".repeat(119) + "\u2003",
            "",
            "   ",
            "\t\r\n")) {
      assertInvalidRename(mapper.writeValueAsString(Map.of("title", title)));
    }
    assertInvalidRename("{}");
    assertInvalidRename("{\"title\":null}");
  }

  private void assertInvalidRename(final String body) throws Exception {
    for (String id : List.of("c1", "nope")) {
      mockMvc
          .perform(patch("/api/conversations/" + id).contentType("application/json").content(body))
          .andExpect(status().isBadRequest())
          .andExpect(jsonPath("$.title").isString())
          .andExpect(jsonPath("$.title").isNotEmpty());
      verifyNoInteractions(conversationService);
    }
  }

  @Test
  void rename_missingAtValidBoundaries_returnsEmptyNotFound() throws Exception {
    for (String title : List.of("x", "a".repeat(120))) {
      reset(conversationService);
      when(conversationService.rename("nope", title)).thenReturn(Optional.empty());
      mockMvc
          .perform(
              patch("/api/conversations/nope")
                  .contentType("application/json")
                  .content(mapper.writeValueAsString(Map.of("title", title))))
          .andExpect(status().isNotFound())
          .andExpect(content().string(""));
      verify(conversationService).rename("nope", title);
      verifyNoMoreInteractions(conversationService);
    }
  }

  @Test
  void list_returnsSummaries() throws Exception {
    when(conversationService.list())
        .thenReturn(
            List.of(
                new ConversationSummary(
                    "c1", "Title", "ollama", "m1", Instant.now(), null, null, List.of())));
    mockMvc
        .perform(get("/api/conversations"))
        .andExpect(status().isOk())
        .andExpect(jsonPath("$[0].id").value("c1"))
        .andExpect(jsonPath("$[0].title").value("Title"));
  }

  @Test
  void messages_returnsViews() throws Exception {
    when(conversationService.messages("c1"))
        .thenReturn(
            List.of(
                new MessageView("user", "hi", List.of()),
                new MessageView("assistant", "hello", List.of())));
    mockMvc
        .perform(get("/api/conversations/c1/messages"))
        .andExpect(status().isOk())
        .andExpect(jsonPath("$[1].role").value("assistant"));
  }

  @Test
  void rename_existing_returnsOk() throws Exception {
    when(conversationService.rename(eq("c1"), eq("New")))
        .thenReturn(
            Optional.of(
                new ConversationSummary(
                    "c1", "New", "ollama", "m1", Instant.now(), null, null, List.of())));
    mockMvc
        .perform(
            patch("/api/conversations/c1")
                .contentType("application/json")
                .content("{\"title\":\"New\"}"))
        .andExpect(status().isOk())
        .andExpect(jsonPath("$.title").value("New"));
  }

  @Test
  void rename_missing_returnsNotFound() throws Exception {
    when(conversationService.rename(eq("nope"), eq("New"))).thenReturn(Optional.empty());
    mockMvc
        .perform(
            patch("/api/conversations/nope")
                .contentType("application/json")
                .content("{\"title\":\"New\"}"))
        .andExpect(status().isNotFound());
  }

  @Test
  void delete_returnsNoContent() throws Exception {
    mockMvc.perform(delete("/api/conversations/c1")).andExpect(status().isNoContent());
    verify(conversationService).delete("c1");
  }
}
