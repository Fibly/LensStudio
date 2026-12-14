# Find out what a message means

Open **Help > Messages and troubleshooting** and paste the message into Search. You can also search a short description such as **missing surface**, **save failed**, or **GPU memory**. Search ignores capitalization and most punctuation. Values such as sample counts, filenames, and surface numbers can differ from the examples.

In **Activity**, select a line and choose **Explain message**. In Jitter, **Explain message** opens Help for the current status. Each entry explains what happened, what to do next, and where to learn more.

## Read the message type first

| Type | What it tells you | What to do |
| --- | --- | --- |
| Error | The requested operation or check could not finish with its current inputs. | Read the reason, correct the named condition, and retry. |
| Warning | A limitation, fallback, or unsupported optional feature needs review. | Check whether the result still meets your needs. |
| Status | A tool is working, waiting for input, or reporting a completed action. | Follow its instruction or wait for the operation to finish. |

**Ready** means the current image update has finished. **Updating** means a calculation is in progress. **Stale** means a displayed analysis belongs to an earlier lens design. Choose **Update** before using it as a current result. **Failed** marks an unsuccessful analysis; its accompanying message gives the reason.

## Common messages

| Message or symptom | Meaning and next step |
| --- | --- |
| The referenced surface was removed. | Jitter has an allowed input pointing to an old lens surface. Open **Allowed changes > Refresh list**, remove outdated rows, add the intended current surfaces, and check their bounds. |
| Select independent variables or permitted structural changes | Jitter has nothing it can change. Add an input in **Allowed changes** and give it a useful lower and upper bound. |
| Variable bounds must be finite and ordered | Use real numbers, with the lower bound smaller than the upper bound. Check the displayed units. |
| The starting design does not meet the search settings | Read the following reason. Edit the lens or review the named limit under **Constraints**, then rerun. |
| Goals, inputs or bounds changed after this run | The candidate was measured for different settings. Choose **Start new run** before applying a candidate. |
| CPU verification did not converge | The candidate has not passed the independent checks needed for applying it. Inspect the validation details and use sufficient sampling and evaluation time. |
| Checkpoint belongs to a different request or native engine | Resume with the original design, inputs, and matching calculation package. For a changed design, choose **Start new run**, or open the candidate with **Use candidate as new start** in **Saved runs…**. |
| A selected goal has no qualified pretrained head | Optional guidance cannot predict this goal. Measured search can continue. Keep the optical features and validation your task needs. |
| CPU backend: … | The text after the colon explains why the CPU is being used. Keep working, or run **Help > Troubleshooting tools > Check installation** to investigate the GPU. |
| Save failed / Export failed | Keep the document open. Choose a writable destination, close any program using the output file, and check disk space before retrying. |
| Focal length unavailable / Best focus unavailable | The value could not be calculated. It does not mean zero. Check conditions, stop, geometry, and analysis diagnostics. |
| The design changed after this editor opened | The editor is showing an earlier document state. Choose **Reopen**, make your edits again, and apply them to the current design. |

## If search does not recognize the message

Operating systems, drivers, imported files, and external tools can supply their own text. Help keeps the original message visible and offers the closest guide when no exact entry exists.

1. Copy the complete message, including the operation and any named input.
2. Open **Activity** to check the preceding messages.
3. Save the design in a native project file before changing installation or device settings.
4. When a device or package is involved, choose **Help > Troubleshooting tools > Check installation**.
5. For a repeatable problem, keep the message, the action that caused it, and a small example project. Share a diagnostics export only after reviewing its contents.

## Keeping the reference current

The app ships an offline catalog covering first-party Python errors, validation reasons, warnings, status/progress messages, and native engine diagnostics. It does not scan source files while you use Help. Dynamic values appear as `{value}` in the reference.

For contributors, run `python scripts/update_help_messages.py` after changing user-facing message text. Run the same command with `--check` to verify that the packaged catalog matches the current source. The focused coverage tests check real message-producing forms, matching actual values to templates, and links to related Help topics. Arbitrary OS, driver, and third-party exception wording remains open-ended and uses the unknown-message guidance above.
