package com.example.chatapp.controller.dto;

import jakarta.validation.ConstraintValidator;
import jakarta.validation.ConstraintValidatorContext;

/** Counts code points without changing request data or broadening trim semantics. */
public class TrimmedTitleLengthValidator
    implements ConstraintValidator<TrimmedTitleLength, String> {

  @Override
  public boolean isValid(final String value, final ConstraintValidatorContext context) {
    if (value == null) {
      return true;
    }
    final String trimmed = value.trim();
    return trimmed.codePointCount(0, trimmed.length()) <= 120;
  }
}
