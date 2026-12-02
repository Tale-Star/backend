Feature: Parental controls and personal library

  Background:
    Given a parent is signed in to an account with parental PIN "2468"

  Scenario Outline: Validate the parental PIN
    When the parent enters parental PIN "<pin>"
    Then the API reports that the PIN is <result>

    Examples:
      | pin  | result  |
      | 2468 | valid   |
      | 0000 | invalid |

  Scenario: Save a generated illustration to the personal library
    When the parent requests an illustration of a rabbit in the garden
    And the illustration request is processed
    And the parent saves the illustration as a favorite
    Then the illustration appears among the parent's favorites
    And the parent can open the saved illustration
    And another account cannot view the library item or open the illustration
