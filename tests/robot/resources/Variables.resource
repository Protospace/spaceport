*** Variables ***
${BASE_URL}                 %{PORTAL_TEST_BASE_URL=http://localhost:3000}
${BROWSER}                  chromium
${HEADLESS}                 ${True}
${DEFAULT_TIMEOUT}          10s
${INSTRUCTOR_USERNAME}      robot.ui.instructor
${DIRECTOR_USERNAME}        robot.ui.director
${PAYMENT_MEMBER_USERNAME}  robot.ui.member
${ROLE_TEST_PASSWORD}       RobotOnly-LocalDev-Role!2026-Root
${SHORT_PASSWORD}           short1!
${MESSAGE_TEXT}             Automated public portal smoke message
${VESTABOARD_TEXT}          Hello from Robot Framework
${DRAWING_TEXT}             robot-heart
