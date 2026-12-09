package com.example.chatapp.controller.dto;

import jakarta.validation.Constraint;
import jakarta.validation.Payload;
import java.lang.annotation.ElementType;
import java.lang.annotation.Retention;
import java.lang.annotation.RetentionPolicy;
import java.lang.annotation.Target;

/** Limits a rename title after the same trimming used by persistence. */
@Target(ElementType.FIELD)
@Retention(RetentionPolicy.RUNTIME)
@Constraint(validatedBy = TrimmedTitleLengthValidator.class)
public @interface TrimmedTitleLength {
  String message() default "must contain at most 120 Unicode code points after trimming";

  Class<?>[] groups() default {};

  Class<? extends Payload>[] payload() default {};
}
